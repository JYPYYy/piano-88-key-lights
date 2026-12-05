"""Bounded browser quality API and loopback-only authenticated device bridge.

The bridge is the only write path for device state, and it never trusts a
browser. The browser routes are the only read path for an owner, and they never
trust the device beyond what the strict snapshot schema allows through.
"""
import asyncio
import hmac
import json
import time
from typing import Annotated, Literal

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from .quality_service import (ACK_STATES, KEYS, MAX_LEVEL, MODES, PEDALS, PROTOCOL,
                              QualityError, QualityService, valid_device)

STATUS = {'device_forbidden': 403, 'device_unbound': 403, 'device_bound_elsewhere': 409,
          'invalid_device_id': 422, 'invalid_request_id': 422}
LOOPBACK_HOSTS = ('127.0.0.1', '::1')
STREAMS_PER_OWNER = 4
STREAM_TICK_S = 0.5
STREAM_HEARTBEAT_S = 5.0
STREAM_MAX_S = 300.0      # streams are rotated rather than held open forever; EventSource reconnects

Token = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r'^[0-9a-zA-Z_-]+$')]
OptionalToken = Annotated[str, StringConstraints(max_length=64, pattern=r'^[0-9a-zA-Z_-]*$')]
Count = Annotated[int, Field(ge=0, le=2 ** 53 - 1)]


class LightCalibration(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    anchors: list[float] = Field(min_length=3, max_length=3)
    offsets: list[float] = Field(min_length=88, max_length=88)
    width: Literal[3, 4]

    @model_validator(mode='after')
    def validate_centres(self):
        if any(a < 0 or a > 175 for a in self.anchors):
            raise ValueError('anchor outside strip')
        direction = 1 if self.anchors[2] > self.anchors[0] else -1
        if any(direction * (b-a) <= 0 for a, b in zip(self.anchors, self.anchors[1:])):
            raise ValueError('anchors must be monotonic')
        whites, previous = 0, None
        for key in range(88):
            black = (key + 21) % 12 in (1, 3, 6, 8, 10)
            x = whites if black else whites + 0.5
            if not black: whites += 1
            segment = 0 if x <= 23.5 else 1
            left, right = (0.5, 23.5) if segment == 0 else (23.5, 51.5)
            centre = self.anchors[segment] + (x-left)/(right-left) * (self.anchors[segment+1]-self.anchors[segment]) + self.offsets[key]
            if centre < 0 or centre > 175 or (previous is not None and direction * (centre-previous) <= 0):
                raise ValueError('key centres cross or leave strip')
            previous = centre
        return self


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['start', 'stop', 'renew', 'mode', 'calibrate', 'brightness', 'calibration_preview', 'calibration_restore']
    local_test: bool = False
    brightness: Annotated[int, Field(ge=0, le=MAX_LEVEL)] | None = None
    calibration: LightCalibration | None = None
    request_id: Token | None = None
    boot_id: Token | None = None
    session_id: Token | None = None
    mode: Literal[MODES] = 'off'
    color: list[Annotated[int, Field(ge=0, le=MAX_LEVEL)]] = Field(
        default_factory=lambda: [MAX_LEVEL] * 3, min_length=3, max_length=3)
    targets: list[Annotated[int, Field(ge=21, le=108)]] = Field(default_factory=list, max_length=16)
    follow_start_us: Count | None = None

    @model_validator(mode='after')
    def validate_targets(self):
        if self.follow_start_us is not None and self.mode != 'follow':
            raise ValueError('follow_start_us only applies to follow')
        if self.action in ('calibration_preview', 'calibration_restore') and (self.mode != 'off' or self.targets):
            raise ValueError('calibration operations do not switch modes')
        if self.local_test and self.action != 'start':
            raise ValueError('local_test only applies to start')
        if (self.action == 'brightness') != (self.brightness is not None):
            raise ValueError('brightness requires an exclusive level')
        if self.action == 'brightness' and (self.mode != 'off' or self.targets):
            raise ValueError('brightness does not switch mode')
        if self.mode == 'breath' and self.action != 'mode':
            raise ValueError('breath requires mode command')
        if (self.action in ('calibrate', 'calibration_preview')) != (self.calibration is not None):
            raise ValueError('calibrate requires calibration exclusively')
        if self.mode == 'locate':
            if self.action != 'mode' or not self.targets or len(set(self.targets)) != len(self.targets):
                raise ValueError('locate requires unique target notes')
            if not self.color[0] or len(set(self.color)) != 1:
                raise ValueError('locate requires one nonzero brightness')
        elif self.mode == 'follow':
            # 跟弹的目标由设备按曲子推进，浏览器给不了，也不该给。
            if self.action != 'mode' or self.targets:
                raise ValueError('follow takes no targets')
            if not self.color[0] or len(set(self.color)) != 1:
                raise ValueError('follow requires one nonzero brightness')
        elif self.targets:
            raise ValueError('targets only apply to locate')
        return self


class Binding(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    device_id: Annotated[str, StringConstraints(min_length=4, max_length=64)]


class LedObservation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    midi: Annotated[int, Field(ge=21, le=108)]
    status: Literal['pass', 'fail', 'unverified']
    note: Annotated[str, StringConstraints(max_length=160)] = ''


class VisualReport(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    visual_checks: dict[Literal['direction', 'all_on', 'all_off', 'red', 'green', 'blue',
                                'white', 'scan', 'random', 'echo'],
                        Literal['pass', 'fail', 'unverified']]
    led_observations: list[LedObservation] = Field(default_factory=list, max_length=88)
    observed_boot_id: Token | None = None
    observed_session_started: float | None = None

    @model_validator(mode='after')
    def unique_observations(self):
        if len({item.midi for item in self.led_observations}) != len(self.led_observations):
            raise ValueError('duplicate key observation')
        if self.led_observations and (self.observed_boot_id is None or self.observed_session_started is None):
            raise ValueError('observation requires a session identity')
        return self


class Control(BaseModel):
    """One key or pedal as the device observed it. Message counts and press
    counts are separate: a repeated same-direction control change is a message,
    not another press."""
    model_config = ConfigDict(extra='forbid', strict=True)
    held: bool
    complete: bool
    value: Annotated[int, Field(ge=0, le=127)]
    presses: Count
    releases: Count
    messages: Count

    @model_validator(mode='before')
    @classmethod
    def unpack_wire_control(cls, value):
        if isinstance(value, list):
            if len(value) != 6:
                raise ValueError('compact control requires six fields')
            return dict(zip(('held', 'complete', 'value', 'presses', 'releases', 'messages'), value))
        return value


class LiveInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    epoch: Count
    sequence: Count
    sample_age_ms: Count
    pedals: list[Annotated[int, Field(ge=-1, le=127)]] = Field(min_length=3, max_length=3)


class LiveNoteEvent(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sequence: Count
    time_us: Count
    note: Annotated[int, Field(ge=21, le=108)]
    velocity: Annotated[int, Field(ge=0, le=127)]


class LiveEvents(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    epoch: Count
    sequence: Count
    sampled_us: Count
    connected: bool
    overflow: bool
    held: list[Annotated[int, Field(ge=21, le=108)]] = Field(max_length=88)
    events: list[LiveNoteEvent] = Field(max_length=128)

    @model_validator(mode='after')
    def coherent_events(self):
        if len(set(self.held)) != len(self.held):
            raise ValueError('duplicate held note')
        previous_sequence, previous_time = 0, 0
        for event in self.events:
            if event.sequence <= previous_sequence or event.sequence > self.sequence or \
                    event.time_us < previous_time or event.time_us > self.sampled_us:
                raise ValueError('invalid event sequence or time')
            previous_sequence, previous_time = event.sequence, event.time_us
        if not self.connected and (self.held or self.events):
            raise ValueError('disconnected input must be clear')
        return self


class FollowProgress(BaseModel):
    """跟弹弹到哪儿了。判定在设备上，这里只是它报上来的进度。

    total 为 0 表示没在跟弹或还没载入曲子；此时 index 和 notes 必须也是 0，
    否则就是自相矛盾的进度，宁可整份快照拒掉也不让页面显示一个假数字。
    index == total 表示整首弹完。
    """
    model_config = ConfigDict(extra='forbid', strict=True)
    index: Annotated[int, Field(ge=0, le=65535)]
    total: Annotated[int, Field(ge=0, le=65535)]
    notes: Annotated[int, Field(ge=0, le=16)]      # 这一组实际有几个音，可能多于灯能点的
    # 按错的次数。只是计数，不参与任何判定——按错本来就不阻塞推进。
    wrong: Annotated[int, Field(ge=0, le=65535)] = 0        # 当前这一组，换组归零
    wrong_total: Annotated[int, Field(ge=0, le=65535)] = 0  # 本次跟弹累计

    @model_validator(mode='after')
    def coherent(self):
        if self.total == 0 and (self.index or self.notes or self.wrong or self.wrong_total):
            raise ValueError('progress without a loaded score')
        if self.index > self.total:
            raise ValueError('group index past the end of the score')
        if self.wrong > self.wrong_total:
            raise ValueError('this group cannot have more wrong notes than the whole run')
        return self


class SoftwareTiming(BaseModel):
    """Same-device software timestamps, never optical latency."""
    model_config = ConfigDict(extra='forbid', strict=True)
    rmt_last_us: Count
    rmt_max_us: Count
    rmt_failures: Count
    rmt_skipped: Count
    input_to_submit_last_us: Count
    input_to_submit_max_us: Count


class Snapshot(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    protocol: Literal[PROTOCOL]
    boot_id: Token
    firmware: Annotated[str, StringConstraints(max_length=32, pattern=r'^[0-9a-zA-Z_.+-]*$')]
    snapshot_sequence: Count
    active: bool
    interrupted: bool
    light_fault: bool
    input_connected: bool | None = None
    supports_locate: bool = False
    supports_calibration: bool = False
    supports_follow: bool = False
    supports_follow_seek: bool = False
    supports_local_test: bool = False
    supports_brightness: bool = False
    supports_breath: bool = False
    supports_calibration_preview: bool = False
    calibration_preview: bool = False
    software_timing: SoftwareTiming | None = None
    local_test: bool = False
    local_remaining_ms: Annotated[int, Field(ge=0, le=60000)] = 0
    brightness: Annotated[int, Field(ge=0, le=MAX_LEVEL)] = MAX_LEVEL
    actual_brightness: Annotated[int, Field(ge=0, le=MAX_LEVEL)] = 0
    follow: FollowProgress | None = None
    live_input: LiveInput | None = None
    live_events: LiveEvents | None = None
    mode: Literal[MODES]
    session_id: OptionalToken
    input_epoch: Count
    input_sequence: Count
    max_held: Annotated[int, Field(ge=0, le=KEYS)]
    lease_ms: Annotated[int, Field(ge=0, le=600000)]
    run_ms: Annotated[int, Field(ge=0, le=86400000)]
    ack_id: Count
    ack_status: Literal[ACK_STATES]
    keys: list[Control] = Field(min_length=KEYS, max_length=KEYS)
    pedals: list[Control] = Field(min_length=PEDALS, max_length=PEDALS)


async def bounded_json(request, limit):
    data = bytearray()
    async with asyncio.timeout(5):
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise ValueError('body_too_large')
            data.extend(chunk)
    return json.loads(data)


async def parsed(request, model, limit, code):
    try:
        return model.model_validate(await bounded_json(request, limit)), None
    except (ValueError, ValidationError, TimeoutError):
        return None, JSONResponse({'code': code}, status_code=422)


def install_quality(app, path, bridge_key=None):
    service = QualityService(path)
    app.state.quality = service
    app.state.quality_bridge_key = bridge_key
    streams = {}
    waiters: dict[str, set[asyncio.Event]] = {}
    app.state.quality_streams = streams

    def notify_device(device: str) -> None:
        for event in list(waiters.get(device, ())):
            event.set()

    app.state.notify_quality_device = notify_device

    @app.exception_handler(QualityError)
    async def quality_error(request, error):
        return JSONResponse({'code': str(error)}, status_code=STATUS.get(str(error), 409))

    def device_param(device):
        if not valid_device(device):
            raise QualityError('invalid_device_id')
        return device

    @app.get('/music/v1/quality/devices')
    async def devices(request: Request):
        return {'items': service.devices(request.state.music_subject, request.state.music_controller),
                'unbound': service.unbound(), 'protocol': PROTOCOL}

    @app.post('/music/v1/quality/bindings')
    async def bind(request: Request):
        body, error = await parsed(request, Binding, 512, 'invalid_quality_binding')
        if error is not None:
            return error
        result = service.bind(request.state.music_subject, body.device_id)
        notify_device(body.device_id)
        return result

    @app.delete('/music/v1/quality/bindings/{device}')
    async def unbind(device: str, request: Request):
        target = device_param(device)
        result = service.unbind(request.state.music_subject, target)
        notify_device(target)
        return result

    @app.get('/music/v1/quality/reports')
    async def reports(request: Request):
        return {'items': service.reports(request.state.music_subject)}

    @app.post('/music/v1/quality/{device}/commands')
    async def command(device: str, request: Request):
        device_param(device)
        body, error = await parsed(request, Command, 4096, 'invalid_quality_command')
        if error is not None:
            return error
        result = service.command(request.state.music_subject, device,
                                 request.state.music_controller, body.model_dump())
        notify_device(device)
        return result

    @app.post('/music/v1/quality/{device}/reports')
    async def save_report(device: str, request: Request):
        device_param(device)
        body, error = await parsed(request, VisualReport, 65536, 'invalid_quality_report')
        if error is not None:
            return error
        return service.save_report(request.state.music_subject, device, body.visual_checks,
                                   request.state.music_controller,
                                   observations=[item.model_dump() for item in body.led_observations],
                                   observed_boot=body.observed_boot_id,
                                   observed_started=body.observed_session_started)

    @app.get('/music/v1/quality/{device}/events')
    async def events(device: str, request: Request):
        device_param(device)
        owner = request.state.music_subject
        controller = request.state.music_controller
        service.authorize(owner, device)
        token = request.cookies.get('piano_music')
        if streams.get(owner, 0) >= STREAMS_PER_OWNER:
            return JSONResponse({'code': 'too_many_quality_streams'}, status_code=429)
        streams[owner] = streams.get(owner, 0) + 1

        async def stream():
            previous = None
            started = time.monotonic()
            last_sent = started
            wake_event = asyncio.Event()
            device_waiters = waiters.setdefault(device, set())
            device_waiters.add(wake_event)
            try:
                yield 'retry: 1000\n\n'
                while (time.monotonic() - started) < STREAM_MAX_S and not await request.is_disconnected():
                    wake_event.clear()
                    session = await asyncio.to_thread(app.state.accounts.session, token)
                    if not session or session['username'] != owner:
                        yield 'event: signed_out\ndata: {}\n\n'
                        return
                    payload = json.dumps(service.status(owner, device, controller), sort_keys=True)
                    now = time.monotonic()
                    if payload != previous or (now - last_sent) >= STREAM_HEARTBEAT_S:
                        yield 'data: ' + payload + '\n\n'
                        previous, last_sent = payload, now
                    try:
                        await asyncio.wait_for(wake_event.wait(), timeout=STREAM_TICK_S)
                    except asyncio.TimeoutError:
                        pass
            except (QualityError, asyncio.CancelledError):
                # A revoked binding or a dropped client ends the stream; the
                # browser reconnects and sees the real error on a normal route.
                return
            finally:
                device_waiters.discard(wake_event)
                if not device_waiters:
                    waiters.pop(device, None)
                streams[owner] = streams.get(owner, 1) - 1
                if streams[owner] <= 0:
                    streams.pop(owner, None)

        return StreamingResponse(stream(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

    @app.post('/internal/quality/{device}/sync')
    async def sync(device: str, request: Request):
        supplied = request.headers.get('x-quality-bridge', '')
        host = request.client.host if request.client else None
        if not bridge_key or host not in LOOPBACK_HOSTS or not hmac.compare_digest(supplied, bridge_key):
            return JSONResponse({'code': 'bridge_forbidden'}, status_code=403)
        if not valid_device(device):
            return JSONResponse({'code': 'invalid_device_id'}, status_code=422)
        body, error = await parsed(request, Snapshot, 65536, 'invalid_quality_snapshot')
        if error is not None:
            return error
        result = service.sync(device, body.model_dump())
        practice_store = getattr(app.state, 'practice', None)
        if practice_store is not None:
            record = practice_store.get(device)
            if record is not None:
                from .practice_api import summary
                result['practice'] = summary(record)
        notify_device(device)
        return result
