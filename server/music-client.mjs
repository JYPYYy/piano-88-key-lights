export class MusicClient {
  constructor(fetcher = globalThis.fetch.bind(globalThis)) {
    this.fetcher = fetcher;
    this.csrf = null;
  }

  async request(path, options = {}) {
    const response = await this.fetcher('/music/v1' + path, {
      ...options, credentials: 'same-origin', cache: 'no-store',
      headers: {...options.headers, ...(this.csrf && options.method && options.method !== 'GET'
        ? {'X-Music-CSRF': this.csrf} : {})},
    });
    let body;
    try { body = await response.json(); }
    catch (cause) {
      if (cause.name === 'AbortError') throw cause;
      const error = new Error('服务器返回了无法读取的结果，请重新查看曲库状态。');
      error.status = response.status;
      throw error;
    }
    if (!response.ok) {
      const messages = {
        401: '请先登录音乐服务。', 403: '当前操作未获允许。',
        404: '曲谱不存在或不属于当前账号。',
        409: '草稿或请求状态已变化，请重新打开后确认。',
        413: '文件或请求过大，请选择较短的片段。',
        422: '内容无法解析，请检查文件或确认信息。',
        503: '音乐存储暂不可用，未确认保存成功。',
      };
      const importMessages = {
        invalid_smf_header: '文件不是有效的 MIDI，请选择原始 .mid 或 .midi 文件，改扩展名无效。',
        truncated_track: 'MIDI 文件不完整，请重新下载后上传。',
        invalid_track_chunk: 'MIDI 音轨结构无效，请换用完整的原始文件。',
        no_notes: '这份 MIDI 没有可导入的音符。',
        unsupported_smf_type: '暂不支持这种 MIDI 格式，请导出为 SMF 0 或 1。',
        unsupported_smpte: '暂不支持 SMPTE 时间格式，请导出为按拍计时的 MIDI。',
        duration_limit: '曲目时长超过当前导入上限，请先截取较短片段。',
        note_limit: '音符数量超过当前导入上限，请减少轨道或截取片段。',
        upload_timeout: '上传超时，请检查网络并查看曲库后再重试。',
        screenshot_empty: '图片是空的，未创建截图草稿。',
        screenshot_too_large: '截图不能超过 8 MiB，未创建草稿。',
        unsupported_screenshot_type: '截图格式不支持，请选择 PNG、JPEG 或 WebP。',
        screenshot_draft_not_found: '截图草稿不存在或不属于当前账号。',
        screenshot_annotation_required: '请先保存至少一个人工标注音符，再生成曲谱预览。',
        screenshot_preview_locked: '这份截图预览已经确认，不能再修改；请新建草稿继续校对。',
      };
      const qualityMessages = {
        device_offline: '设备当前不在线，未开始质检；请检查供电与网络后重试。',
        firmware_incompatible: '这台设备的固件还不支持质检，请先升级固件。',
        device_forbidden: '这台设备未绑定到当前账号。',
        device_bound_elsewhere: '这台设备已绑定到别的账号，不能重复绑定。',
        device_unbound: '这台设备还没有绑定到任何账号。',
        controller_busy: '另一处正在控制这台设备，请等对方停止后再开始。',
        session_active: '这台设备已有一场质检在进行。',
        stale_session: '质检会话已变化，请重新开始一场。',
        stale_boot: '设备刚刚重启过，请重新开始一场质检。',
        no_session: '质检尚未开始或已结束，请重新开始一场。',
        lease_expired: '控制租约已过期，设备会自行全灭；请重新开始一场。',
        too_many_quality_streams: '同一账号打开的质检页面太多，请关掉一些再试。',
        invalid_quality_command: '质检命令不合法，未下发到设备。',
        invalid_quality_snapshot: '设备上报的质检数据不合法，已拒绝。',
        invalid_quality_report: '质检记录内容不合法，未保存。',
        invalid_device_id: '设备编号不合法。',
      };
      const titleMessages = {title_required: '名字不能为空，也不能只有空格。',
        invalid_title: '名字最多 200 个字符。'};
      const titleMessage = path.endsWith('/title') && Object.hasOwn(titleMessages, body.code)
        ? titleMessages[body.code] : null;
      const qualityMessage = path.startsWith('/quality/') &&
        Object.hasOwn(qualityMessages, body.code) ? qualityMessages[body.code] : null;
      const importMessage = (path === '/imports/midi' || path.startsWith('/imports/screenshot') ||
        path.startsWith('/screenshot-drafts/')) && Object.hasOwn(importMessages, body.code)
        ? importMessages[body.code] : null;
      const error = new Error(titleMessage || qualityMessage || importMessage ||
        messages[response.status] || '请求失败，请查看当前曲库状态。');
      error.status = response.status;
      error.code = body.code;
      throw error;
    }
    return body;
  }

  async session() {
    const session = await this.request('/session');
    this.csrf = session.csrf_token;
    return session;
  }

  async login(username, password) {
    const session = await this.request('/login', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({username, password})});
    this.csrf = session.csrf_token;
  }

  async logout() {
    await this.request('/logout', {method: 'POST'});
    this.csrf = null;
  }

  list(before = null) {
    return this.request('/scores' + (before === null ? '' : '?before=' + encodeURIComponent(before)));
  }

  importMidi(file) {
    if (file.size === 0) throw new Error('文件是空的，请重新选择 MIDI 文件。');
    if (file.size > 2 * 1024 * 1024) throw new Error('MIDI 文件不能超过 2 MiB。');
    return this.request('/imports/midi', {
      method: 'POST', headers: {'Content-Type': 'application/octet-stream',
        'X-Midi-Filename': encodeURIComponent(file.name || '')}, body: file,
    });
  }

  importScreenshot(file) {
    const allowed = ['image/png', 'image/jpeg', 'image/webp'];
    if (!allowed.includes(file.type)) throw new Error('截图识谱只接受 PNG、JPEG 或 WebP 图片。');
    if (file.size === 0) throw new Error('图片是空的，请重新选择。');
    if (file.size > 8 * 1024 * 1024) throw new Error('截图不能超过 8 MiB。');
    return this.request('/imports/screenshot', {
      method: 'POST', headers: {'Content-Type': file.type, 'X-Filename': file.name || 'score-image'}, body: file,
    });
  }

  screenshotDrafts(before = null) {
    return this.request('/screenshot-drafts' + (before === null ? '' : '?before=' + encodeURIComponent(before)));
  }
  screenshotDraft(id) { return this.request('/screenshot-drafts/' + encodeURIComponent(id)); }
  screenshotPreview(id) { return this.request('/screenshot-drafts/' + encodeURIComponent(id) + '/preview'); }
  annotateScreenshot(id, annotation) {
    return this.request('/screenshot-drafts/' + encodeURIComponent(id) + '/annotations', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(annotation),
    });
  }
  draft(id) { return this.request('/drafts/' + encodeURIComponent(id)); }

  rename(draftId, title) {
    return this.request('/drafts/' + encodeURIComponent(draftId) + '/title', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({title}),
    });
  }
  revision(id) { return this.request('/revisions/' + encodeURIComponent(id)); }

  confirm(draft, requestId) {
    return this.request('/drafts/' + encodeURIComponent(draft.draft_id) + '/confirm', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({expected_draft_hash: draft.draft_hash, request_id: requestId}),
    });
  }

  deleteScore(draftId) {
    return this.request('/drafts/' + encodeURIComponent(draftId), {
      method: 'DELETE',
    });
  }
}
