/* 夜练 Piano Companion · F1 产品原型
 *
 * 这是一个离线原型：不联网、不上传文件、不调用任何模型、不连接任何设备。
 * 所有数据来自 product-contract.fixture.json（adapter 单点加载），
 * 不把模拟数据散落在各个渲染函数里。
 *
 * 文件结构：
 *   1. Music    音高与 88 键（纯函数，可在 Node 里直接测）
 *   2. Timing   tick ↔ 秒，tempo map 分段积分与速度倍率
 *   3. Groups   把音符按起点合成目标组（和弦 = 同一起点的一组音）
 *   4. WaitEngine    等待模式状态机
 *   5. RhythmEngine  节奏模式状态机（时间轴不因错音停止）
 *   6. ScoreStore    不可变 revision、改谱提案、确认、撤销
 *   7. Stage         练习舞台投影：键盘几何、音条、引擎游标与受控插值
 *   8. Adapter       数据加载（fetch 失败时回退到内置同源副本）
 *   9. UI            仅在浏览器里运行
 *
 * 1–8 全部不碰 DOM，ui-behavior.test.js 用 node --test 直接断言它们的状态变化。
 */
(function (global) {
  'use strict';

  var SIM_NOTICE = '模拟演示 · 未连接真琴 · 不上传文件/调用AI';

  // ─────────────────────────────────────────────────────────────
  // 内置 fixture 副本
  // 由 product-contract.fixture.json 注入，勿手改；
  // ui-behavior.test.js 会断言两者深度相等，防止改了 JSON 忘了同步。
  // 存在的唯一理由：用 file:// 直接打开时 fetch 本地 JSON 会被 CORS 拦掉。
  // ─────────────────────────────────────────────────────────────
  // >>> EMBEDDED_CONTRACT_BEGIN
  var EMBEDDED_CONTRACT = {
    "schema_version": "f1-prototype-1",
    "kind": "SIMULATION_FIXTURE",
    "simulation": true,
    "notice": "模拟演示 · 未连接真琴 · 不上传文件/调用AI",
    "generated": "2026-09-08",
    "provenance": "本文件全部内容为本项目自制的教学短段与流程示例。不含任何第三方曲谱数据，不代表任何真实曲目已被找到、下载或获得授权。",
    "device": {
      "connected": false,
      "reason": "F1 原型不连接任何设备。这里的状态恒为未连接，不会因为点击按钮变成已连接。",
      "calibration_revision": "cal-demo-0",
      "calibration_note": "示例编号，未写入任何真实设备。"
    },
    "scores": [
      {
        "id": "etude-c5",
        "title": "C 大调五音与和弦短练习",
        "composer": "本项目自制",
        "arranger": "本项目自制",
        "source": "本原型自制教学短段",
        "license": "自制素材，可自由用于本项目测试",
        "difficulty": "入门",
        "hands": "R",
        "ppq": 480,
        "total_ticks": 9600,
        "meter_map": [
          {
            "tick": 0,
            "numerator": 4,
            "denominator": 4
          }
        ],
        "tempo_map": [
          {
            "tick": 0,
            "us_per_quarter": 500000
          }
        ],
        "summary": "五个单音、一个 C-E-G 和弦、同一个和弦重复一次、同一个单音重复一次，最后一段带踏板。刚好覆盖等待模式要验的四种情况。",
        "revisions": [
          {
            "id": "r1",
            "parent": null,
            "state": "approved",
            "created": "2026-09-08",
            "by": "自制素材",
            "label": "原始版本",
            "notes": [
              {
                "id": "n1",
                "start_tick": 0,
                "duration_tick": 480,
                "pitch": 60,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "n2",
                "start_tick": 480,
                "duration_tick": 480,
                "pitch": 62,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "n3",
                "start_tick": 960,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "n4",
                "start_tick": 1440,
                "duration_tick": 480,
                "pitch": 65,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "n5",
                "start_tick": 1920,
                "duration_tick": 960,
                "pitch": 67,
                "velocity": 84,
                "hand": "R"
              },
              {
                "id": "n6",
                "start_tick": 2880,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 78,
                "hand": "R"
              },
              {
                "id": "n7",
                "start_tick": 3360,
                "duration_tick": 480,
                "pitch": 60,
                "velocity": 78,
                "hand": "R"
              },
              {
                "id": "n8",
                "start_tick": 3840,
                "duration_tick": 900,
                "pitch": 60,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "n9",
                "start_tick": 3840,
                "duration_tick": 900,
                "pitch": 64,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "n10",
                "start_tick": 3840,
                "duration_tick": 900,
                "pitch": 67,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "n11",
                "start_tick": 4800,
                "duration_tick": 900,
                "pitch": 60,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "n12",
                "start_tick": 4800,
                "duration_tick": 900,
                "pitch": 64,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "n13",
                "start_tick": 4800,
                "duration_tick": 900,
                "pitch": 67,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "n14",
                "start_tick": 5760,
                "duration_tick": 480,
                "pitch": 67,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "n15",
                "start_tick": 6240,
                "duration_tick": 480,
                "pitch": 67,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "n16",
                "start_tick": 7680,
                "duration_tick": 1920,
                "pitch": 60,
                "velocity": 76,
                "hand": "R"
              }
            ],
            "pedal": [
              {
                "tick": 7680,
                "cc": 64,
                "value": 127
              },
              {
                "tick": 9600,
                "cc": 64,
                "value": 0
              }
            ]
          }
        ],
        "edit_demo": {
          "note_id": "n3",
          "field": "pitch",
          "to": 65,
          "reason": "演示用：把第三个音 E4 改成 F4，时值与其他音都不动。",
          "uncertainty": "这是原型内置的示例改动，不是模型给出的建议。"
        }
      },
      {
        "id": "etude-hands",
        "title": "双手交替短练习",
        "composer": "本项目自制",
        "arranger": "本项目自制",
        "source": "本原型自制教学短段",
        "license": "自制素材，可自由用于本项目测试",
        "difficulty": "入门",
        "hands": "both",
        "ppq": 480,
        "total_ticks": 7680,
        "meter_map": [
          {
            "tick": 0,
            "numerator": 4,
            "denominator": 4
          }
        ],
        "tempo_map": [
          {
            "tick": 0,
            "us_per_quarter": 600000
          }
        ],
        "summary": "右手旋律与左手低音交替，用来演示分手练习。左右手是人工标注的，不是从轨道号推出来的。",
        "revisions": [
          {
            "id": "r1",
            "parent": null,
            "state": "approved",
            "created": "2026-09-08",
            "by": "自制素材",
            "label": "原始版本",
            "notes": [
              {
                "id": "h1",
                "start_tick": 0,
                "duration_tick": 960,
                "pitch": 48,
                "velocity": 70,
                "hand": "L"
              },
              {
                "id": "h2",
                "start_tick": 0,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "h3",
                "start_tick": 480,
                "duration_tick": 480,
                "pitch": 65,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "h4",
                "start_tick": 960,
                "duration_tick": 960,
                "pitch": 55,
                "velocity": 70,
                "hand": "L"
              },
              {
                "id": "h5",
                "start_tick": 960,
                "duration_tick": 480,
                "pitch": 67,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "h6",
                "start_tick": 1440,
                "duration_tick": 480,
                "pitch": 65,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "h7",
                "start_tick": 1920,
                "duration_tick": 960,
                "pitch": 48,
                "velocity": 70,
                "hand": "L"
              },
              {
                "id": "h8",
                "start_tick": 1920,
                "duration_tick": 960,
                "pitch": 64,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "h9",
                "start_tick": 2880,
                "duration_tick": 960,
                "pitch": 55,
                "velocity": 70,
                "hand": "L"
              },
              {
                "id": "h10",
                "start_tick": 2880,
                "duration_tick": 960,
                "pitch": 60,
                "velocity": 82,
                "hand": "R"
              },
              {
                "id": "h11",
                "start_tick": 3840,
                "duration_tick": 1920,
                "pitch": 43,
                "velocity": 68,
                "hand": "L"
              },
              {
                "id": "h12",
                "start_tick": 3840,
                "duration_tick": 480,
                "pitch": 62,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "h13",
                "start_tick": 4320,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "h14",
                "start_tick": 4800,
                "duration_tick": 960,
                "pitch": 65,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "h15",
                "start_tick": 5760,
                "duration_tick": 1920,
                "pitch": 48,
                "velocity": 70,
                "hand": "L"
              },
              {
                "id": "h16",
                "start_tick": 5760,
                "duration_tick": 1920,
                "pitch": 60,
                "velocity": 80,
                "hand": "R"
              }
            ],
            "pedal": []
          }
        ],
        "edit_demo": {
          "note_id": "h13",
          "field": "pitch",
          "to": 65,
          "reason": "演示用：右手第二小节的 E4 改成 F4。",
          "uncertainty": "原型内置示例，不是模型建议。"
        }
      },
      {
        "id": "etude-keys",
        "title": "认键练习：跨八度找音",
        "composer": "本项目自制",
        "arranger": "本项目自制",
        "source": "本原型自制教学短段",
        "license": "自制素材，可自由用于本项目测试",
        "difficulty": "入门",
        "hands": "R",
        "ppq": 480,
        "total_ticks": 5760,
        "meter_map": [
          {
            "tick": 0,
            "numerator": 4,
            "denominator": 4
          }
        ],
        "tempo_map": [
          {
            "tick": 0,
            "us_per_quarter": 700000
          }
        ],
        "summary": "散布在不同八度的单音，含黑键，用来演示认键与音名显示。",
        "revisions": [
          {
            "id": "r1",
            "parent": null,
            "state": "approved",
            "created": "2026-09-08",
            "by": "自制素材",
            "label": "原始版本",
            "notes": [
              {
                "id": "k1",
                "start_tick": 0,
                "duration_tick": 720,
                "pitch": 60,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "k2",
                "start_tick": 960,
                "duration_tick": 720,
                "pitch": 72,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "k3",
                "start_tick": 1920,
                "duration_tick": 720,
                "pitch": 66,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "k4",
                "start_tick": 2880,
                "duration_tick": 720,
                "pitch": 57,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "k5",
                "start_tick": 3840,
                "duration_tick": 720,
                "pitch": 46,
                "velocity": 80,
                "hand": "L"
              },
              {
                "id": "k6",
                "start_tick": 4800,
                "duration_tick": 720,
                "pitch": 74,
                "velocity": 80,
                "hand": "R"
              }
            ],
            "pedal": []
          }
        ],
        "edit_demo": {
          "note_id": "k3",
          "field": "pitch",
          "to": 67,
          "reason": "演示用：把 F#4 改成 G4。",
          "uncertainty": "原型内置示例，不是模型建议。"
        }
      },
      {
        "id": "import-unlabeled",
        "title": "导入样例：尚未标注左右手",
        "composer": "本项目自制",
        "arranger": "本项目自制",
        "source": "本原型自制教学短段",
        "license": "自制素材，可自由用于本项目测试",
        "difficulty": "入门",
        "hands": "unknown",
        "ppq": 480,
        "total_ticks": 3840,
        "meter_map": [
          {
            "tick": 0,
            "numerator": 4,
            "denominator": 4
          }
        ],
        "tempo_map": [
          {
            "tick": 0,
            "us_per_quarter": 500000
          },
          {
            "tick": 960,
            "us_per_quarter": 1000000
          }
        ],
        "summary": "模拟后端 midi-preview-v1 刚导入的状态：hand 恒为 unknown，人工标注之前分手练习没有任何目标。曲中第 3 拍变速，用来验证音长换算。",
        "revisions": [
          {
            "id": "r1",
            "parent": null,
            "state": "review_required",
            "created": "2026-09-08",
            "by": "模拟导入",
            "label": "导入草稿（待人工校对）",
            "notes": [
              {
                "id": "x1",
                "start_tick": 0,
                "duration_tick": 480,
                "pitch": 60,
                "velocity": 80,
                "hand": "unknown"
              },
              {
                "id": "x2",
                "start_tick": 480,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 80,
                "hand": "unknown"
              },
              {
                "id": "x3",
                "start_tick": 960,
                "duration_tick": 480,
                "pitch": 67,
                "velocity": 80,
                "hand": "unknown"
              },
              {
                "id": "x4",
                "start_tick": 1920,
                "duration_tick": 960,
                "pitch": 72,
                "velocity": 80,
                "hand": "unknown"
              }
            ],
            "pedal": []
          }
        ],
        "edit_demo": {
          "note_id": "x2",
          "field": "pitch",
          "to": 65,
          "reason": "演示用：把 E4 改成 F4。",
          "uncertainty": "原型内置示例，不是模型建议。"
        }
      },
      {
        "id": "etude-tempo-shift",
        "title": "变速短段（480 tick 处由 120 转 60 BPM）",
        "composer": "本项目自制",
        "arranger": "本项目自制",
        "source": "本原型自制教学短段",
        "license": "自制素材，仅用于本项目演示",
        "difficulty": "入门",
        "hands": "both",
        "ppq": 480,
        "total_ticks": 1920,
        "meter_map": [
          {
            "tick": 0,
            "numerator": 4,
            "denominator": 4
          }
        ],
        "tempo_map": [
          {
            "tick": 0,
            "us_per_quarter": 500000
          },
          {
            "tick": 480,
            "us_per_quarter": 1000000
          }
        ],
        "summary": "专门用来验证跨变速换算的短段：PPQ 480，tick 0 起是 120 BPM，tick 480 起变成 60 BPM，所以 tick 960 落在 1.5 秒。第二个音 n2 跨过变速点（start 240、时长 480 tick），实际时长必须按 T(720)−T(240)=0.75 秒算，不能按“480 tick 恒定像素速度”糊过去。",
        "revisions": [
          {
            "id": "r1",
            "parent": null,
            "state": "approved",
            "created": "2026-09-09",
            "by": "本项目自制",
            "label": "初版",
            "notes": [
              {
                "id": "t1",
                "start_tick": 0,
                "duration_tick": 240,
                "pitch": 60,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "t2",
                "start_tick": 240,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "t3",
                "start_tick": 480,
                "duration_tick": 240,
                "pitch": 67,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "t4",
                "start_tick": 960,
                "duration_tick": 480,
                "pitch": 72,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "t5",
                "start_tick": 0,
                "duration_tick": 480,
                "pitch": 48,
                "velocity": 80,
                "hand": "L"
              },
              {
                "id": "t6",
                "start_tick": 960,
                "duration_tick": 480,
                "pitch": 55,
                "velocity": 80,
                "hand": "L"
              },
              {
                "id": "t7",
                "start_tick": 1440,
                "duration_tick": 480,
                "pitch": 60,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "t8",
                "start_tick": 1440,
                "duration_tick": 480,
                "pitch": 64,
                "velocity": 80,
                "hand": "R"
              },
              {
                "id": "t9",
                "start_tick": 1440,
                "duration_tick": 480,
                "pitch": 67,
                "velocity": 80,
                "hand": "R"
              }
            ],
            "pedal": []
          }
        ],
        "edit_demo": {
          "note_id": "t3",
          "field": "pitch",
          "to": 69,
          "reason": "演示用：把 G4 改成 A4。",
          "uncertainty": "原谱未知，这只是演示，不是模型建议。"
        }
      }
    ],
    "recent_practice": [
      {
        "score_id": "etude-c5",
        "revision_id": "r1",
        "mode": "wait",
        "hand": "R",
        "loop": "第 3 小节（和弦段）",
        "when": "示例记录 · 不是真实练习历史",
        "note": "F1 不保存任何练习数据，这一条是 fixture 里的固定示例。"
      }
    ],
    "lessons": [
      {
        "id": "l-find-c4",
        "group": "认键",
        "title": "找到中央 C",
        "goal": "在 88 键里找到 MIDI 60。",
        "task": {
          "type": "find-key",
          "targets": [
            60
          ],
          "hint": "C4 = MIDI 60。有些设备把它叫 C3，那只是音名显示，不改 MIDI 号。"
        }
      },
      {
        "id": "l-octave",
        "group": "认键",
        "title": "高一个八度",
        "goal": "从中央 C 往上找 C5。",
        "task": {
          "type": "find-key",
          "targets": [
            72
          ],
          "hint": "一个八度是 12 个半音，60 + 12 = 72。"
        }
      },
      {
        "id": "l-chord-c",
        "group": "和弦",
        "title": "C 大三和弦",
        "goal": "同时按下 C4、E4、G4。",
        "task": {
          "type": "chord",
          "targets": [
            60,
            64,
            67
          ],
          "hint": "三个键一起按叫和弦（这里是 C 大三和弦）。它不是「一个调」——调是整首曲子的调性语境，和弦是同时发声的一组音。"
        }
      },
      {
        "id": "l-hands",
        "group": "分手",
        "title": "先只练右手",
        "goal": "把左手静音，只判定右手目标。",
        "task": {
          "type": "hand-select",
          "score_id": "etude-hands",
          "hand": "R",
          "hint": "左右手是人工标注，不是轨道号自动推断。"
        }
      },
      {
        "id": "l-duration",
        "group": "时值",
        "title": "四分音符与八分音符",
        "goal": "看清 piano roll 上音符长度的区别。",
        "task": {
          "type": "inspect",
          "score_id": "etude-c5",
          "hint": "长度是 duration_tick，不是画面宽度。缩放只改画面。"
        }
      },
      {
        "id": "l-pedal",
        "group": "踏板",
        "title": "弹下 → 踩下 → 松键 → 抬踏板",
        "goal": "按顺序完成四步，理解延音踏板保持的是声音，不是手指。（本原型不发声）",
        "task": {
          "type": "pedal-sequence",
          "steps": [
            "按下 C4",
            "踩下踏板（CC64 ≥ 64）",
            "松开 C4",
            "抬起踏板"
          ],
          "hint": "踏板让声音继续，但目标音仍然必须由手指重新按下。踏板不能代替按键。注意：本原型只演示这四步操作，没有合成踏板延音，全程不会有声音——不要把\"听不到\"当成踏板没生效。",
          "audio": "not_implemented"
        }
      }
    ],
    "search_demo": {
      "example_query": "帮我找有何不可钢琴曲",
      "disclaimer": "以下全部是本原型内置的流程示例。没有发起任何网络请求，没有调用任何模型，也没有找到、下载或获得任何真实曲目的授权。",
      "steps": [
        {
          "id": "s1",
          "label": "先查你自己的曲库",
          "detail": "按标题、作者、编曲者在已导入的曲目里匹配。",
          "result": "0 条命中：本原型里只有 3 个自制教学短段。"
        },
        {
          "id": "s2",
          "label": "再检索许可明确的来源",
          "detail": "真实实现里会走白名单连接器，只返回候选来源，不自动下载。",
          "result": "返回 3 个候选条目（模拟），全部需要人工核查许可。"
        },
        {
          "id": "s3",
          "label": "许可与可用性判定",
          "detail": "没有许可证据的来源不入库，付费墙不绕过，登录墙不绕过。",
          "result": "本次没有可直接使用的合法文件。给出替代方案，不空转也不虚构资源。"
        }
      ],
      "candidates": [
        {
          "id": "c1",
          "label": "候选 A · 双手独奏改编",
          "hands": "双手独奏",
          "key": "降 B 大调",
          "duration": "约 3:40",
          "license_status": "待核查",
          "license_note": "模拟条目。本原型没有联网，也没有核实任何权利人。"
        },
        {
          "id": "c2",
          "label": "候选 B · 右手旋律简化",
          "hands": "右手为主",
          "key": "C 大调",
          "duration": "约 2:10",
          "license_status": "需购买",
          "license_note": "模拟条目。付费墙不绕过。"
        },
        {
          "id": "c3",
          "label": "候选 C · 来源不明的用户上传",
          "hands": "未知",
          "key": "未知",
          "duration": "未知",
          "license_status": "无授权证据",
          "license_note": "模拟条目。来源不明的文件不入库。"
        }
      ],
      "alternatives": [
        "上传你已购买或已获授权的 MIDI（F1 未接通解析，只有入口）",
        "先用自制的《C 大调五音与和弦短练习》做同难度替代",
        "记下来源链接与失败原因，等许可核实后再入库"
      ]
    },
    "import_channels": [
      {
        "id": "midi",
        "label": "MIDI 文件",
        "status": "未接通",
        "detail": "F1 不读取文件内容，也不上传。选择文件后只显示文件名，不会显示导入成功。",
        "next": "F2 接通后：SMF type 0/1 → 确定性规范化事件 → piano roll 预览 → 人工批准 revision"
      },
      {
        "id": "image",
        "label": "截图 / 照片",
        "status": "未接通",
        "detail": "F1 只展示后续的人工校对流程，不做任何识别。",
        "next": "标记五线谱/简谱 → 多页排序 → 裁剪旋转 → 低置信逐小节人工确认 → 草稿 revision"
      },
      {
        "id": "audio",
        "label": "音频 MP3",
        "status": "暂不支持",
        "detail": "音频转谱是独立的高不确定性研究项。本阶段不做，也不会把 MP3 当 MIDI 解析。",
        "next": "另案评估，不混进截图识谱"
      }
    ],
    "maintenance": {
      "entries": [
        {
          "id": "net",
          "label": "网络与连接",
          "status": "未接通",
          "detail": "F1 不发起任何设备请求。"
        },
        {
          "id": "input",
          "label": "琴输入自检",
          "status": "未接通",
          "detail": "需要真实 USB-MIDI 设备，本原型用屏幕键盘模拟输入。"
        },
        {
          "id": "led",
          "label": "灯位校准",
          "status": "未接通",
          "detail": "逐键 note→LED 映射，必须实测，不用公式套。"
        },
        {
          "id": "logs",
          "label": "设备日志",
          "status": "未接通",
          "detail": "维护页在 /admin/ui，是另一个已有的只读页面，本原型不嵌入它。"
        }
      ],
      "mapping_issue": {
        "question": "「按键映射错」具体是哪一种？",
        "branches": [
          {
            "id": "transpose",
            "label": "按 C4，屏幕显示 D4",
            "kind": "输入侧诊断",
            "explain": "这是输入 transpose / 八度命名 / 琴自身移调设置的问题。先核对琴上的 TRANSPOSE 与 OCTAVE 设置，再看设备端的输入 transpose。",
            "produces": "设备输入设置诊断结论",
            "never": "绝不会因此移调你的曲库，也不会改任何 score revision。"
          },
          {
            "id": "led",
            "label": "屏幕显示 C4 正确，但灯亮在旁边",
            "kind": "设备 LED 校准",
            "explain": "这是灯带物理位置与琴键的对应问题，要逐键实测记录 note → LED index 集合，允许一键对多颗灯与单键 override。",
            "produces": "calibration_revision（只写设备校准，不动曲谱）",
            "never": "绝不用 MIDI→2*n 这种固定公式，也绝不靠改曲谱来掩盖灯位偏移。"
          }
        ]
      }
    },
    "practice_defaults": {
      "chord_window_ms": 250,
      "chord_window_note": "F1 未实现：等待模式引擎完全不看时间，只判断\"这一组目标是否都被新按下且仍按住\"。一个很早的音加一个很晚的音在本原型里也会算按齐。250ms 是待实现的教学默认候选值，不是音乐学标准，也不代表现有测试覆盖了同时性窗口。",
      "rhythm_algorithm": "rhythm-v1-prototype",
      "rhythm_window_ms": 180,
      "rhythm_note": "参考反馈，不是客观音乐水平评分。原型用可控模拟时钟，不是真实设备时钟。节奏模式的 ±180ms 窗口是实现了的；等待模式的和弦同时性窗口没有实现。",
      "speed_options": [
        0.5,
        0.75,
        1
      ],
      "chord_window_implemented": false,
      "loop_window_policy": "边界截断窗口",
      "loop_window_note": "循环内，靠近 B 的目标其容错窗口被 B 截断：到 B 就必须结算，每个目标每圈恰好结算一次，不会因为回绕而凭空消失，也不会重复计分。过了截断窗口不能再补命中。",
      "loop_supported_modes": [
        "wait",
        "rhythm"
      ],
      "loop_unsupported_note": "演示播放/认键/踏板不支持 A–B 循环：它们没有可回绕的目标序列。本轮不为它们新建循环播放能力，只是明确禁用并说明原因。",
      "seek_implemented": true,
      "seek_note": "节奏模式 seekMs(ms) 夹到 [起点, 终点]（有循环时夹到 A–B）；等待模式 seekToGroup(index) 夹到目标组范围。两者都会重新进入目标组，手上还按着的目标仍然要先松开再重按，不因为定位就放行。"
    },
    "backend_contract_proposal": {
      "status": "PROPOSAL_NOT_FROZEN",
      "note": "以下是前端在 F2 之后需要的接口形状提案。后端尚未确认，路径未冻结，F1 前端不调用其中任何一个。",
      "endpoints": [
        {
          "method": "POST",
          "path": "(待定)/assets",
          "purpose": "上传 MIDI/图片资产，返回 asset_id 与摘要",
          "blocking_for": "曲库导入"
        },
        {
          "method": "GET",
          "path": "(待定)/jobs/{job_id}",
          "purpose": "解析/识谱作业状态",
          "blocking_for": "导入进度显示"
        },
        {
          "method": "GET",
          "path": "(待定)/scores",
          "purpose": "曲库列表与来源/许可字段",
          "blocking_for": "曲库页"
        },
        {
          "method": "GET",
          "path": "(待定)/scores/{id}/revisions/{rev}",
          "purpose": "取规范化事件、tempo map、稳定 note ID",
          "blocking_for": "工作台 piano roll"
        },
        {
          "method": "POST",
          "path": "(待定)/scores/{id}/revisions",
          "purpose": "基于 base_revision 的乐观锁提交 note patch",
          "blocking_for": "改谱确认"
        },
        {
          "method": "POST",
          "path": "(待定)/scores/{id}/approve",
          "purpose": "人工批准 revision",
          "blocking_for": "设备下载"
        },
        {
          "method": "POST",
          "path": "(待定)/practice/sessions",
          "purpose": "开练习会话，绑定 revision/模式/手别/速度",
          "blocking_for": "练习模式"
        },
        {
          "method": "GET",
          "path": "(待定)/practice/sessions/{id}/snapshot",
          "purpose": "设备权威状态：playing tick、pressed set、pedal、seq",
          "blocking_for": "回前台恢复"
        },
        {
          "method": "GET",
          "path": "(待定)/devices/{id}/calibration",
          "purpose": "逐键 note→LED 映射与 override",
          "blocking_for": "灯位校准"
        }
      ]
    },
    "not_implemented": {
      "chord_simultaneity_window": "等待模式没有任何计时逻辑，250ms 窗口未实现。",
      "strict_wait_mode": "原来声明过 strict 参数但没有任何分支使用，本轮已从引擎里删除，不留假选项。",
      "pedal_sustain_audio": "没有合成 CC64 延音，踏板课不发声，只演示操作步骤。",
      "real_midi_parsing": "F1 不解析文件内容；导入入口只显示文件名并声明未接通。",
      "device_io": "不连接任何设备，屏幕键盘替代 USB-MIDI 输入。",
      "loop_for_demo_keys_pedal": "演示/认键/踏板的循环未实现，且已在界面上明确禁用，不显示\"真回绕\"。",
      "sheet_music_view": "没有五线谱渲染，瀑布流和编辑 piano roll 都不是乐谱视图。",
      "finger_hints": "没有指法提示：本原型不判断你用了哪根手指，也没有人工标注的指法数据。",
      "accompaniment": "没有\"未选手自动伴奏\"：不练的那只手不会被播放出来。",
      "real_ai_proposal": "AI 调参区只回放 fixture 里写死的模拟提案，不调用任何模型。"
    },
    "stage_defaults": {
      "lead_ms": 3000,
      "trail_ms": 400,
      "white_key_px": 46,
      "black_key_px": 30,
      "key_geometry_note": "黑键 30px 是琴键几何例外，不是通用触区：相邻黑键中心只隔一个白键宽，再宽就会互相压住。补偿在高度上（黑键 92px、白键 148px，白键下方留 56px 完全不被遮挡）。除琴键外的所有控件仍按 44×44。",
      "cursor_sources": {
        "rhythm": "engine.state.timeMs —— 由 startRhythmTimer 每 100ms 推进的模拟时钟",
        "wait": "当前目标组的 start_tick 经 tempo map + 倍率换算 —— 引擎不前进，画面就不前进",
        "demo": "演示播放自己的墙钟（Date.now 差值）—— 它不是练习引擎，不参与判定"
      },
      "interpolation_note": "requestAnimationFrame 只负责画，不是第二个走谱时钟：引擎没在走时一毫秒都不补，最多补一个引擎 tick 的间隔（100ms），且绝不越过循环 B 点或总时长。",
      "render_note": "只构建可视窗口内的音条，并复用已有节点；不每帧重建整首曲子。",
      "seek_policy": "定位是跳转，不是演奏：跳过去的目标既不算命中也不算漏音，单独记 skipped；定位之后本轮计数从 0 重新开始，summary 里 seeked=true，不冒充完整一遍的成绩。"
    }
  };
  // <<< EMBEDDED_CONTRACT_END

  // ═══════════════════════════ 1. Music ═══════════════════════════

  var MIDI_MIN = 21;              // A0
  var MIDI_MAX = 108;             // C8
  var BLACK_PC = [1, 3, 6, 8, 10];
  var SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  var FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];

  var Music = {
    MIDI_MIN: MIDI_MIN,
    MIDI_MAX: MIDI_MAX,

    isBlack: function (midi) {
      return BLACK_PC.indexOf(((midi % 12) + 12) % 12) >= 0;
    },

    // 科学音高记法：C4 = MIDI 60。部分设备把它叫 C3，那只是音名显示，不改 MIDI 号。
    octave: function (midi) {
      return Math.floor(midi / 12) - 1;
    },

    name: function (midi, useFlat) {
      var pc = ((midi % 12) + 12) % 12;
      return (useFlat ? FLAT_NAMES : SHARP_NAMES)[pc] + Music.octave(midi);
    },

    // 无调性语境时同音异名两个都给，不把 MIDI 自带音名当唯一正确拼写
    nameBoth: function (midi) {
      if (!Music.isBlack(midi)) { return Music.name(midi, false); }
      return Music.name(midi, false) + ' / ' + Music.name(midi, true);
    },

    inRange: function (midi) {
      return midi >= MIDI_MIN && midi <= MIDI_MAX;
    },

    // 两个范围不是一回事，别混：
    //   MIDI 协议音高 0–127（后端 midi-preview-v1 的 Note.pitch 就是这个范围）
    //   本原型这台 88 键钢琴能弹的 21–108
    // 而且必须是整数：65.5 和字符串 "65" 都不是合法音高。
    isMidiPitch: function (v) {
      return typeof v === 'number' && Number.isInteger(v) && v >= 0 && v <= 127;
    },

    isPlayablePitch: function (v) {
      return Music.isMidiPitch(v) && v >= MIDI_MIN && v <= MIDI_MAX;
    },

    // 全部 88 个键，带布局所需的白键序号
    keys: function () {
      var out = [];
      var whiteIndex = 0;
      for (var m = MIDI_MIN; m <= MIDI_MAX; m++) {
        var black = Music.isBlack(m);
        out.push({
          midi: m,
          black: black,
          name: Music.name(m, false),
          nameBoth: Music.nameBoth(m),
          // 黑键挂在它左边那个白键的右边界上，不是横向等距的第 n 格
          whiteIndex: black ? whiteIndex - 1 : whiteIndex
        });
        if (!black) { whiteIndex += 1; }
      }
      return out;
    },

    whiteCount: function () {
      return Music.keys().filter(function (k) { return !k.black; }).length;
    },

    // 灯位必须逐键实测记录，这里只给出"未校准"的显式空结果。
    // 绝不提供 midi → 2*n 之类的固定公式。
    ledMappingFor: function () {
      return { mapped: false, reason: '灯位必须逐键实测校准，本原型没有任何设备数据，也不用公式推算。' };
    }
  };

  // ═══════════════════════════ 2. Timing ═══════════════════════════

  var Timing = {
    // Δseconds = Δticks × us_per_quarter / (PPQ × 1e6)，按 tempo map 分段积分
    tickToSeconds: function (tempoMap, ppq, tick) {
      var map = (tempoMap && tempoMap.length) ? tempoMap.slice() : [{ tick: 0, us_per_quarter: 500000 }];
      map.sort(function (a, b) { return a.tick - b.tick; });
      var sec = 0;
      for (var i = 0; i < map.length; i++) {
        var segStart = map[i].tick;
        var segEnd = (i + 1 < map.length) ? map[i + 1].tick : Infinity;
        if (tick <= segStart) { break; }
        var span = Math.min(tick, segEnd) - segStart;
        if (span > 0) { sec += span * map[i].us_per_quarter / (ppq * 1000000); }
        if (tick <= segEnd) { break; }
      }
      return sec;
    },

    secondsToTick: function (tempoMap, ppq, seconds) {
      var map = (tempoMap && tempoMap.length) ? tempoMap.slice() : [{ tick: 0, us_per_quarter: 500000 }];
      map.sort(function (a, b) { return a.tick - b.tick; });
      var acc = 0;
      for (var i = 0; i < map.length; i++) {
        var segStart = map[i].tick;
        var segEnd = (i + 1 < map.length) ? map[i + 1].tick : Infinity;
        var perTick = map[i].us_per_quarter / (ppq * 1000000);
        var segSeconds = (segEnd === Infinity) ? Infinity : (segEnd - segStart) * perTick;
        if (seconds <= acc + segSeconds) {
          return Math.round(segStart + (seconds - acc) / perTick);
        }
        acc += segSeconds;
      }
      return null;
    },

    // 慢练是把 tempo map 每一段的时长同比拉长，不是用一个固定 BPM 抹掉曲中变化
    scaledSeconds: function (seconds, speed) {
      return seconds / (speed || 1);
    },

    // 一个音符实际响多久 = T(start+dur) - T(start)，再除以练习倍率。
    // 绝不能写成 T(duration_tick)：那等于把时长当成"从 0 tick 起算的绝对位置"，
    // 曲中换速度时会算错（480 tick 的音在慢一半的段落应该是 1s，不是 0.5s）。
    spanSeconds: function (tempoMap, ppq, startTick, durationTick, speed) {
      var a = Timing.tickToSeconds(tempoMap, ppq, startTick);
      var b = Timing.tickToSeconds(tempoMap, ppq, startTick + durationTick);
      return (b - a) / (speed || 1);
    },

    // tick → 第几小节第几拍（1 起算），按 meter map 走
    tickToBarBeat: function (meterMap, ppq, tick) {
      var map = (meterMap && meterMap.length) ? meterMap.slice() : [{ tick: 0, numerator: 4, denominator: 4 }];
      map.sort(function (a, b) { return a.tick - b.tick; });
      var bar = 1;
      var cursor = 0;
      for (var i = 0; i < map.length; i++) {
        var m = map[i];
        var next = (i + 1 < map.length) ? map[i + 1].tick : Infinity;
        // 分母是 8 时一拍不是四分音符
        var ticksPerBeat = ppq * 4 / m.denominator;
        var ticksPerBar = ticksPerBeat * m.numerator;
        var limit = Math.min(tick, next);
        if (limit > cursor) {
          var bars = Math.floor((limit - cursor) / ticksPerBar);
          bar += bars;
          cursor += bars * ticksPerBar;
        }
        if (tick < next) {
          var beat = Math.floor((tick - cursor) / ticksPerBeat) + 1;
          return { bar: bar, beat: beat, ticksPerBar: ticksPerBar, meter: m.numerator + '/' + m.denominator };
        }
        cursor = next;
      }
      return { bar: bar, beat: 1, ticksPerBar: ppq * 4, meter: '4/4' };
    },

    fmtClock: function (seconds) {
      var s = Math.max(0, seconds);
      var m = Math.floor(s / 60);
      var r = s - m * 60;
      return m + ':' + (r < 10 ? '0' : '') + r.toFixed(1);
    }
  };

  // ═══════════════════════════ 3. Groups ═══════════════════════════

  // 同一起点的音符合成一组 = 和弦。三个键一起按叫和弦，不是"一个调"。
  function buildGroups(notes, hand) {
    var list = (hand && hand !== 'both')
      ? notes.filter(function (n) { return n.hand === hand; })
      : notes.slice();
    var byTick = {};
    list.forEach(function (n) {
      var k = String(n.start_tick);
      if (!byTick[k]) { byTick[k] = []; }
      byTick[k].push(n);
    });
    return Object.keys(byTick)
      .map(Number)
      .sort(function (a, b) { return a - b; })
      .map(function (tick, i) {
        var members = byTick[String(tick)];
        var pitches = members.map(function (n) { return n.pitch; })
          .sort(function (a, b) { return a - b; });
        return {
          index: i,
          tick: tick,
          pitches: pitches,
          noteIds: members.map(function (n) { return n.id; }),
          isChord: pitches.length > 1
        };
      });
  }

  /* 按手别拆分时必须交代清楚：
   *   - 选了 R/L，源里 hand=unknown 的音符会被排除在目标之外；
   *   - 后端 midi-preview-v1 的 Note.hand 目前恒为 "unknown"，
   *     也就是说导入的曲子在人工标注之前，任何一只手都会是 0 个目标。
   * 所以这里返回未标注数量，界面必须显示出来，不能悄悄丢掉后当"练完了"。
   */
  function analyzeHand(notes, hand) {
    var total = notes.length;
    var unknown = notes.filter(function (n) {
      return !n.hand || n.hand === 'unknown';
    }).length;
    var groups = buildGroups(notes, hand);
    var picked = (hand && hand !== 'both')
      ? notes.filter(function (n) { return n.hand === hand; }).length
      : total;
    return {
      groups: groups,
      total: total,
      unknown: unknown,
      picked: picked,
      hand: hand || 'both',
      empty: groups.length === 0,
      // 一句能直接显示给用户的解释
      reason: groups.length > 0 ? ''
        : (unknown === total && total > 0
          ? '这首曲子的音符还没有标注左右手（hand=unknown），所以任何一只手都没有目标。'
          : (total === 0 ? '这个版本里没有音符。'
            : '这一手没有音符。' + (unknown > 0 ? '另有 ' + unknown + ' 个音符未标注左右手。' : '')))
    };
  }

  // ═══════════════════════════ 4. WaitEngine ═══════════════════════════

  /* 等待模式规则（对应 PRD 5.1）：
   *   - 目标音必须是本组开始之后的**新 NoteOn**，且在整组完成时仍被按住。
   *   - 上一组按住不放带过来的音要先释放再重按，否则一直按着不能自动过关。
   *   - 错音只提示、不前进，也不重置已经按对的目标。
   *   - CC64 踏板只改踏板状态，永远不能满足任何目标音。
   *   - loop=true 时最后一组完成后回绕到第一组；回绕后手上还按着的目标同样要先松开。
   *
   * 明确没有实现的部分：
   *   - **同时性计时窗口**。fixture 里的 chord_window_ms=250 只是一个待实现的默认值，
   *     本引擎完全不看时间，只看"这一组的目标是不是都被新按下且还按着"。
   *     所以一个很早的音加一个很晚的音在这里也算按齐——真实实现必须补 250ms 窗口。
   *   - 严格模式（出错后强制松开多余音）。原来有个 strict 参数但没有任何分支用它，
   *     这一轮直接删掉，不留声明了却不生效的选项。
   */
  function createWaitEngine(cfg) {
    var groups = (cfg && cfg.groups) || [];
    var loop = !!(cfg && cfg.loop);
    var empty = groups.length === 0;

    var st = {
      cursor: 0,
      held: {},
      satisfied: {},
      blocked: {},        // 从上一组带过来、必须先松开的目标音
      wrongCount: 0,
      wrongPitch: null,
      retries: 0,
      completed: 0,
      laps: 0,
      seeks: 0,
      seeked: false,
      pedalDown: false,
      pedalValue: 0,
      // 没有目标 ≠ 练完了。零组时 empty=true、finished 恒为 false，
      // 界面必须显示"无该手目标"，不能显示完成或给成绩。
      empty: empty,
      finished: false,
      chordWindowMs: null,      // 未实现，显式留 null 而不是抄 fixture 里的 250
      lastEvent: 'idle',
      message: ''
    };

    function group() { return groups[st.cursor] || null; }

    function enterGroup() {
      st.satisfied = {};
      st.blocked = {};
      var g = group();
      if (!g) { if (!st.empty) { st.finished = true; } return; }
      g.pitches.forEach(function (p) {
        if (st.held[p]) { st.blocked[p] = true; }
      });
    }

    function complete() {
      var g = group();
      if (!g) { return false; }
      return g.pitches.every(function (p) {
        return st.satisfied[p] === true && st.held[p] === true;
      });
    }

    function tryAdvance() {
      if (!complete()) { return false; }
      st.completed += 1;
      st.cursor += 1;
      if (st.cursor >= groups.length) {
        if (loop) {
          // 真正回绕：回到选区第一组。手上还按着的目标会在 enterGroup 里被标成
          // "先松开"，所以循环第二圈同样要释放重按，不是按住不动就一直过。
          st.laps += 1;
          st.cursor = 0;
          enterGroup();
          st.lastEvent = 'loop';
          st.message = '循环回到选区开头（第 ' + (st.laps + 1) + ' 遍）。按住不放的音要先松开。';
          return true;
        }
        st.finished = true;
        st.lastEvent = 'finished';
        // 定位过就不是完整一遍。跳到尾组按完还说"全部完成"是在冒充整首练完。
        st.message = st.seeked
          ? '从定位处开始的这一段练完了。本轮用过定位，**不是完整一遍**。'
          : '这一段的目标组全部完成。';
        return true;
      }
      enterGroup();
      st.lastEvent = 'advance';
      st.message = '这一组按对了，进入下一组。';
      return true;
    }

    var api = {
      kind: 'wait',
      state: st,
      groups: groups,
      group: group,

      loop: loop,

      /* 最小但真实的定位：直接跳到第 index 组。
       * 三件事必须说清楚，否则就是"假成功"：
       *   1. 跳过去的组**不算已完成**。所以本轮计数从 0 重新开始，
       *      而不是把 completed 直接设成 index 冒充成绩。
       *   2. 跳过去之后照样走 enterGroup()：手上还按着的目标仍然要先松开再重按，
       *      不会因为"我定位了一下"就放行。
       *   3. summary 里 seeked=true，明说这不是完整跑下来的一遍。
       */
      seekToGroup: function (index) {
        if (st.empty) {
          st.lastEvent = 'seek-rejected';
          st.message = '这一手没有目标组，没有可定位的位置。';
          return st;
        }
        if (typeof index !== 'number' || !isFinite(index)) {
          st.lastEvent = 'seek-rejected';
          st.message = '定位位置不是一个有效数字，已忽略。';
          return st;
        }
        var i = Math.max(0, Math.min(Math.round(index), groups.length - 1));
        st.cursor = i;
        st.completed = 0;
        st.wrongCount = 0;
        st.wrongPitch = null;
        st.retries = 0;
        st.laps = 0;
        st.finished = false;
        st.satisfied = {};
        st.blocked = {};
        enterGroup();
        st.seeks += 1;
        st.seeked = true;
        st.lastEvent = 'seek';
        st.message = '已定位到第 ' + (i + 1) + ' / ' + groups.length + ' 组。'
          + '计数从这里重新开始，跳过去的组不算已完成。'
          + '手上还按着的目标仍然要先松开再重按。';
        return st;
      },

      reset: function () {
        st.cursor = 0;
        // reset 是"开新一轮"，必须把上一轮残留的按住状态清掉，
        // 否则停止/重启之后旧的 held 会让新按下的目标被判成"要先松开"（鬼按住）。
        // 注意：循环回绕走的是 tryAdvance/enterGroup，不经过这里，
        // 所以同一轮里"按住不放要先松再按"的约束不受影响。
        st.held = {};
        st.pedalDown = false;
        st.pedalValue = 0;
        st.satisfied = {};
        st.blocked = {};
        st.wrongCount = 0;
        st.wrongPitch = null;
        st.retries = 0;
        st.completed = 0;
        st.laps = 0;
        st.seeks = 0;
        st.seeked = false;
        st.finished = false;
        st.lastEvent = 'idle';
        st.message = '';
        enterGroup();
        return st;
      },

      noteOn: function (pitch) {
        st.held[pitch] = true;
        var g = group();
        if (!g || st.finished) {
          st.lastEvent = 'ignored';
          return st;
        }
        if (g.pitches.indexOf(pitch) >= 0) {
          if (st.blocked[pitch]) {
            // 正常 MIDI 流不会在没有 NoteOff 时再来 NoteOn；真收到就当重复事件，不放行
            st.lastEvent = 'need-release';
            st.message = Music.name(pitch) + ' 是上一组按住带过来的，要先松开再重新按下。';
            return st;
          }
          st.satisfied[pitch] = true;
          st.lastEvent = 'hit';
          st.message = Music.name(pitch) + ' 按对了。';
          tryAdvance();
        } else {
          // 错音：只反馈，不前进，也不清掉已经按对的目标
          st.wrongCount += 1;
          st.wrongPitch = pitch;
          st.lastEvent = 'wrong';
          st.message = '弹错了：' + Music.name(pitch) + ' 不在这一组里。已按对的音保留，松开错音继续。';
        }
        return st;
      },

      // 系统发起的清理（切后台、重来、切模式）走这里：
      // 它和用户主动松手不是一回事，不能算进 retries 这种给用户看的统计。
      releaseAllSilently: function () {
        st.held = {};
        st.satisfied = {};
        st.blocked = {};
        st.pedalDown = false;
        st.pedalValue = 0;
        st.wrongPitch = null;
        return st;
      },

      noteOff: function (pitch) {
        delete st.held[pitch];
        if (st.blocked[pitch]) {
          delete st.blocked[pitch];
          st.lastEvent = 'release-carry';
          st.message = Music.name(pitch) + ' 已松开，现在可以重新按下它了。';
          return st;
        }
        if (st.satisfied[pitch]) {
          delete st.satisfied[pitch];
          st.retries += 1;
          st.lastEvent = 'release-target';
          st.message = Music.name(pitch) + ' 松开了，这一组要重新按齐。';
          return st;
        }
        if (st.wrongPitch === pitch) {
          st.wrongPitch = null;
          st.lastEvent = 'release-wrong';
          st.message = '错音已松开。';
          return st;
        }
        st.lastEvent = 'release';
        return st;
      },

      // CC64。它可能让声音继续响，但不能代替手指按住或重新触发目标音。
      pedal: function (value) {
        st.pedalValue = value;
        st.pedalDown = value >= 64;
        st.lastEvent = 'pedal';
        st.message = st.pedalDown
          ? '踏板踩下（CC64=' + value + '）。踏板保持的是声音，目标音仍然要手指按。'
          : '踏板抬起（CC64=' + value + '）。';
        return st;
      },

      progress: function () {
        return { done: st.completed, total: groups.length };
      },

      // 小结只统计"这组有没有按对"，不套节奏模式的总分
      summary: function () {
        return {
          mode: 'wait',
          empty: st.empty,
          groupsTotal: groups.length,
          groupsDone: st.completed,
          laps: st.laps,
          looping: loop,
          wrongNotes: st.wrongCount,
          retries: st.retries,
          seeks: st.seeks,
          seeked: st.seeked,
          // partial 是界面唯一该看的"这不是完整一遍"开关：
          // 循环回绕不清它，只有真正重新开始（reset / 重建引擎）才清。
          partial: st.seeked,
          partialLabel: '局部练习',
          seekNote: st.seeked
            ? '本轮用过定位跳转，下面的计数是最近一次定位之后的，不是完整一遍的成绩。'
            : '',
          chordWindowMs: null,
          chordWindowNote: '同时性计时窗口（fixture 里写的 250ms）本轮未实现：'
            + '引擎只看目标是否都被新按下且仍按住，不看两个音相隔多久。',
          note: st.empty
            ? '这一手没有目标音，没有可评价的内容，也不构成完成。'
            : '等待模式只评价目标组有没有按对，不评价节奏，也不给总分。'
        };
      }
    };

    api.reset();
    return api;
  }

  // ═══════════════════════════ 5. RhythmEngine ═══════════════════════════

  /* 节奏模式（对应 PRD 5.2）：
   *   - 倒数结束后时间轴恒定向前；弹错只反馈与计数，**不暂停等待**。
   *   - 只有用户主动暂停会停时间（真实实现里断琴安全暂停是另一种，本原型没有设备）。
   *   - 输出显式标注算法版本与"参考反馈"，不给伪装成客观水平的分数。
   */
  // 一次 advance 最多逐圈结算这么多圈；再多就用乘法一次算完。
  // 防的是有人传进来一个天文数字的 delta 把浏览器卡死。
  var MAX_SETTLE_LAPS = 1000;

  function createRhythmEngine(cfg) {
    var loopMs = (cfg && cfg.loopMs) || null;
    var loopSpan = loopMs ? (loopMs.end - loopMs.start) : 0;
    if (loopMs && loopSpan <= 0) { loopMs = null; loopSpan = 0; }   // 退化选区不当循环

    // 选区一旦确定就**冻结目标集合**：A 之前和 B 之后的音符根本不进这台引擎。
    // 否则会出现"循环前面的音被记成漏音""B 之后的音提前被命中"这类假账。
    var all = ((cfg && cfg.targets) || []).map(function (t) {
      // skipped：被定位跳转越过去的目标。它既不是命中也不是漏音——
      // 用户根本没机会弹它，记成漏音就是给人扣不该扣的分。
      return {
        id: t.id, pitch: t.pitch, atMs: t.atMs,
        matched: false, missed: false, skipped: false, errMs: null
      };
    });
    var targets = loopMs
      ? all.filter(function (t) { return t.atMs >= loopMs.start && t.atMs < loopMs.end; })
      : all;

    var windowMs = (cfg && cfg.windowMs) || 180;
    var totalMs = (cfg && cfg.totalMs) || 0;
    var algorithm = (cfg && cfg.algorithm) || 'rhythm-v1-prototype';

    // empty / 目标数 / 命中 / 漏音全部基于冻结后的选区集合
    var empty = targets.length === 0;

    var st = {
      timeMs: loopMs ? loopMs.start : 0,
      running: false,
      pausedByUser: false,
      matched: 0,
      missed: 0,
      extra: 0,
      skipped: 0,
      seeks: 0,
      seeked: false,
      laps: 0,
      empty: empty,
      clamped: false,
      clampNote: '',
      lastEvent: 'idle',
      message: '',
      finished: false
    };

    // 目标的结算截止时刻。
    // 循环内采用**边界截断窗口**：靠近 B 的目标，其容错窗口被 B 截断，
    // 到 B 就必须结算，不会因为回绕而凭空消失（950ms 的音 + ±180ms 窗口就是这种情况）。
    function deadline(t) {
      var d = t.atMs + windowMs;
      return loopMs ? Math.min(d, loopMs.end) : d;
    }

    /* 「这个目标还在场上吗」只有这一个定义。
     * 之前 sweepMissed / settleLap / noteOn / 界面各写了一遍同样的 filter，
     * 界面那两处漏掉了 skipped —— 于是定位到 1.5s 之后，
     * 顶上还在说"下一个目标 C4 在 0.0s"，指着一个用户根本弹不到的音。
     * 独立复核抓到了这一条。现在所有筛选都必须走 isLive / liveTargets()。 */
    function isLive(t) { return !t.matched && !t.missed && !t.skipped; }

    function sweepMissed() {
      targets.forEach(function (t) {
        if (isLive(t) && st.timeMs > deadline(t)) {
          t.missed = true;
          st.missed += 1;
        }
      });
    }

    // 结算一整圈：这一圈里既没被命中、也还没记过漏的目标，全部记一次漏音。
    // 保证"每个目标每圈恰好结算一次"。
    function settleLap() {
      var n = 0;
      targets.forEach(function (t) {
        // 被跳过的目标不结算成漏音，否则一次定位就凭空多出一串扣分
        if (isLive(t)) { t.missed = true; n += 1; }
      });
      st.missed += n;
      return n;
    }

    function clearLap() {
      targets.forEach(function (t) {
        t.matched = false; t.missed = false; t.skipped = false; t.errMs = null;
      });
    }

    var api = {
      kind: 'rhythm',
      state: st,
      targets: targets,

      // 界面**只能**从这里拿"还该弹的目标"。音条、当前组、下一组、文字反馈
      // 全走它，谁都不许再自己写一遍 filter。
      liveTargets: function () { return targets.filter(isLive); },
      windowMs: windowMs,
      totalMs: totalMs,
      algorithm: algorithm,

      start: function () {
        if (st.empty) {
          st.lastEvent = 'empty';
          st.message = '这一手没有目标音，不开始计时，也不给成绩。';
          return st;
        }
        st.running = true;
        st.pausedByUser = false;
        st.lastEvent = 'start';
        st.message = '时间轴开始走。弹错不会停下来。';
        return st;
      },

      pauseByUser: function () {
        st.pausedByUser = true;
        st.lastEvent = 'pause';
        st.message = '你主动暂停了。这是唯一会停住时间轴的操作。';
        return st;
      },

      resume: function () {
        st.pausedByUser = false;
        st.lastEvent = 'resume';
        return st;
      },

      // 时钟推进。错音绝不调用它，也绝不阻止它。
      advance: function (deltaMs) {
        if (!st.running || st.pausedByUser || st.finished) { return st; }
        if (!(typeof deltaMs === 'number') || !isFinite(deltaMs) || deltaMs < 0) { return st; }
        st.timeMs += deltaMs;

        if (loopMs) {
          if (st.timeMs >= loopMs.end) {
            // 走过了 B：先把这一圈结清，再算跨了几整圈，最后保留余量落回区间内。
            var over = st.timeMs - loopMs.start;
            var laps = Math.floor(over / loopSpan);
            var rest = over - laps * loopSpan;

            // 超大 delta 直接夹住，并如实标记被夹过：
            // 圈数和漏音必须来自同一个数，不能圈数报一百万、漏音只算一千。
            if (laps > MAX_SETTLE_LAPS) {
              laps = MAX_SETTLE_LAPS;
              rest = 0;
              st.clamped = true;
              st.clampNote = '单次 advance 跨过的圈数超过 ' + MAX_SETTLE_LAPS
                + ' 圈，已夹断计数。这不是正常输入，结果按不完整看待。';
            }
            settleLap();                       // 第 1 圈按当前命中情况结算
            if (laps > 1) {
              // 中间那些整圈里一个音都没弹，每圈整组漏音；用乘法一次算完，不逐圈迭代
              st.missed += targets.length * (laps - 1);
            }
            st.laps += laps;
            clearLap();
            st.timeMs = loopMs.start + rest;   // 余量保留，不是粗暴归零
            sweepMissed();                     // 余量里已经过窗口的目标照样结算
            st.lastEvent = 'loop';
            st.message = '循环回到 A 点（第 ' + (st.laps + 1) + ' 遍）。';
            return st;                         // 循环里永远不会"结束"
          }
          sweepMissed();
          return st;
        }

        sweepMissed();
        if (totalMs && st.timeMs >= totalMs) {
          st.timeMs = totalMs;
          st.finished = true;
          st.running = false;
          st.lastEvent = 'finished';
          st.message = '本段结束。';
        }
        return st;
      },

      noteOn: function (pitch) {
        if (!st.running || st.pausedByUser) {
          st.lastEvent = 'ignored';
          return st;
        }
        var best = null;
        var bestErr = Infinity;
        targets.forEach(function (t) {
          if (!isLive(t) || t.pitch !== pitch) { return; }
          // 循环里窗口被 B 截断，B 之后不能再补命中；区间外的音符压根不在 targets 里
          if (st.timeMs > deadline(t)) { return; }
          var err = Math.abs(st.timeMs - t.atMs);
          if (err <= windowMs && err < bestErr) { best = t; bestErr = err; }
        });
        if (best) {
          best.matched = true;
          best.errMs = Math.round(st.timeMs - best.atMs);
          st.matched += 1;
          st.lastEvent = 'hit';
          st.message = Music.name(pitch) + ' 命中，偏差 ' + best.errMs + 'ms。';
        } else {
          st.extra += 1;
          st.lastEvent = 'extra';
          st.message = Music.name(pitch) + ' 不在窗口内的目标里，只记一次多弹，时间轴继续走。';
        }
        return st;
      },

      noteOff: function () { return st; },

      /* 最小但真实的定位。时间轴真的跳过去，不是画面假动一下。
       *   - 夹到合法区间：有循环夹到 [A, B]，没循环夹到 [0, totalMs]。
       *   - 跳过去的目标记 skipped，既不算命中也不算漏音（见 target 的注释）。
       *   - 本轮计数从 0 重新开始，summary 里 seeked=true。
       *     不这样做的话，往回跳会让同一个目标被命中两次，成绩就是假的。
       */
      seekMs: function (ms) {
        if (st.empty) {
          st.lastEvent = 'seek-rejected';
          st.message = '这一手没有目标音，没有可定位的时间轴。';
          return st;
        }
        if (typeof ms !== 'number' || !isFinite(ms)) {
          st.lastEvent = 'seek-rejected';
          st.message = '定位时间不是一个有效数字，已忽略。';
          return st;
        }
        var lo = loopMs ? loopMs.start : 0;
        var hi = loopMs ? loopMs.end : (totalMs || 0);
        var to = Math.max(lo, hi > lo ? Math.min(ms, hi) : ms);
        clearLap();
        st.timeMs = to;
        st.matched = 0;
        st.missed = 0;
        st.extra = 0;
        st.skipped = 0;
        st.laps = 0;
        st.finished = false;
        targets.forEach(function (t) {
          if (to > deadline(t)) { t.skipped = true; st.skipped += 1; }
        });
        st.seeks += 1;
        st.seeked = true;
        st.lastEvent = 'seek';
        st.message = '已定位到 ' + (to / 1000).toFixed(1) + 's。跳过去的 ' + st.skipped
          + ' 个目标记为「跳过」，既不算命中也不算漏音；计数从这里重新开始。';
        return st;
      },

      pedal: function (value) {
        st.lastEvent = 'pedal';
        st.message = '踏板 CC64=' + value + '，节奏模式里踏板单独统计，不算音符命中。';
        return st;
      },

      reset: function () {
        // 用 clearLap()：它是"把每个目标恢复成没弹过"的唯一实现。
        // 之前这里手写了一遍，漏掉 skipped —— 于是
        // seekMs(400) → reset → start → noteOn(60) 命中 0，
        // 因为 C4 还挂着上一次定位留下的 skipped，永远不可命中；
        // 偏偏 seeked 又被清了，界面连"局部练习"的标记都不再显示。
        // 独立复核的反例就是这一条。
        clearLap();
        st.timeMs = loopMs ? loopMs.start : 0;
        st.running = false;
        st.pausedByUser = false;
        st.matched = 0;
        st.missed = 0;
        st.extra = 0;
        st.skipped = 0;
        st.seeks = 0;
        st.seeked = false;
        st.laps = 0;
        // 夹断标记必须跟着这一轮一起清掉，否则触发过一次之后，
        // 之后每一轮全新练习都会永远声称"结果按不完整看待"。
        st.clamped = false;
        st.clampNote = '';
        st.finished = false;
        st.lastEvent = 'idle';
        st.message = '';
        return st;
      },

      loopMs: loopMs,

      summary: function () {
        return {
          mode: 'rhythm',
          algorithm: algorithm,
          windowMs: windowMs,
          empty: st.empty,
          matched: st.matched,
          missed: st.missed,
          extra: st.extra,
          skipped: st.skipped,
          seeks: st.seeks,
          seeked: st.seeked,
          partial: st.seeked,
          partialLabel: '局部练习',
          seekNote: st.seeked
            ? '本轮用过定位跳转。下面的计数是最近一次定位之后的，不是完整一遍的成绩；'
              + '被跳过去的 ' + st.skipped + ' 个目标单独记为「跳过」，没算成漏音。'
            : '',
          laps: st.laps,
          looping: !!loopMs,
          targets: targets.length,
          clamped: st.clamped,
          clampNote: st.clampNote,
          loopWindowPolicy: loopMs
            ? '边界截断窗口：靠近 B 的目标窗口被 B 截断，到 B 必须结算，每目标每圈恰好一次'
            : null,
          clock: 'prototype-simulated',
          label: '参考反馈',
          note: st.empty
            ? '这一手没有目标音，没有可评价的内容，也不构成完成。'
            : '这是原型里的模拟时钟，不是真琴事件时钟。没有延迟校准，也不是客观音乐水平评分。'
        };
      }
    };

    return api;
  }

  // ═══════════════════════════ 6. ScoreStore ═══════════════════════════

  function deepClone(v) { return JSON.parse(JSON.stringify(v)); }

  // 音高不合法时的原因；合法返回 null。propose 与 confirm 都要过它。
  function pitchReason(v) {
    if (typeof v !== 'number' || !Number.isInteger(v)) {
      return '目标音高必须是整数，收到的是 ' + JSON.stringify(v)
        + '（' + typeof v + '）。小数与字符串都不接受。';
    }
    if (!Music.isMidiPitch(v)) {
      return '目标音高 ' + v + ' 超出 MIDI 协议范围 0–127。';
    }
    if (!Music.isPlayablePitch(v)) {
      return '目标音高 ' + v + ' 在 MIDI 协议范围内，但超出这台 88 键钢琴能弹的 21–108。';
    }
    return null;
  }

  /* revision 不可变。撤销 = 把当前引用切回仍然合法的父版本，
   * 不删除任何已创建的版本，审计留痕。 */
  function createScoreStore(score) {
    var revisions = deepClone(score.revisions || []);
    var currentId = revisions.length ? revisions[revisions.length - 1].id : null;
    var pending = null;

    function get(id) {
      for (var i = 0; i < revisions.length; i++) {
        if (revisions[i].id === id) { return revisions[i]; }
      }
      return null;
    }

    function findNote(rev, noteId) {
      for (var i = 0; i < rev.notes.length; i++) {
        if (rev.notes[i].id === noteId) { return rev.notes[i]; }
      }
      return null;
    }

    var api = {
      scoreId: score.id,
      revisions: revisions,

      current: function () { return get(currentId); },
      currentId: function () { return currentId; },
      notes: function () { var r = get(currentId); return r ? r.notes : []; },
      pending: function () { return pending; },

      // 提案：只读 diff，不改任何东西
      propose: function (patch) {
        var rev = get(currentId);
        if (!rev) { return { ok: false, reason: '没有当前版本' }; }
        if (patch.field !== 'pitch') {
          return { ok: false, reason: 'F1 只演示改音高，不改起点/时值/力度。' };
        }
        var n = findNote(rev, patch.noteId);
        if (!n) { return { ok: false, reason: '找不到 note ID：' + patch.noteId }; }
        var bad = pitchReason(patch.to);
        if (bad) { return { ok: false, reason: bad }; }
        if (n.pitch === patch.to) {
          return { ok: false, reason: '目标音高与现在相同，没有需要修改的内容。' };
        }
        pending = {
          op: 'set_pitch',
          note_id: patch.noteId,
          field: 'pitch',
          before: n.pitch,
          after: patch.to,
          before_name: Music.name(n.pitch),
          after_name: Music.name(patch.to),
          start_tick: n.start_tick,
          duration_tick: n.duration_tick,
          base_revision: currentId,
          reason: patch.reason || '',
          uncertainty: patch.uncertainty || '',
          scope_note: '只改这一个 note 的音高，时值与其他音符保持不变。'
        };
        return { ok: true, patch: pending };
      },

      discard: function () { pending = null; },

      // 确认才写新版本；乐观锁挡住 base revision 已变的情况
      confirm: function () {
        if (!pending) { return { ok: false, reason: '没有待确认的修改。' }; }
        if (pending.base_revision !== currentId) {
          return { ok: false, reason: '当前版本已经变了（乐观锁冲突），请重新提案。' };
        }
        // 确认时再校一次：pending 可能被外部改过，不能只信 propose 那一次
        var bad = pitchReason(pending.after);
        if (bad) { pending = null; return { ok: false, reason: bad }; }
        var next = deepClone(get(currentId));
        next.id = 'r' + (revisions.length + 1);
        next.parent = currentId;
        next.state = 'approved';
        next.created = '（原型内生成）';
        next.by = '用户确认';
        next.label = '改谱：' + pending.note_id + ' ' + pending.before_name + ' → ' + pending.after_name;
        next.patch = deepClone(pending);
        var target = findNote(next, pending.note_id);
        target.pitch = pending.after;
        revisions.push(next);
        currentId = next.id;
        pending = null;
        return { ok: true, revision: next };
      },

      // 撤销：当前引用回切到父版本，新版本仍留在历史里
      undo: function () {
        var cur = get(currentId);
        if (!cur || !cur.parent) {
          return { ok: false, reason: '已经是最早的版本，没有可回退的父版本。' };
        }
        var from = cur.id;
        currentId = cur.parent;
        return {
          ok: true,
          from: from,
          to: currentId,
          kept: true,
          note: from + ' 仍保留在版本历史里，撤销只是把当前引用切回 ' + currentId + '。'
        };
      },

      redo: function () {
        for (var i = 0; i < revisions.length; i++) {
          if (revisions[i].parent === currentId) {
            currentId = revisions[i].id;
            return { ok: true, to: currentId };
          }
        }
        return { ok: false, reason: '没有可以前进的版本。' };
      }
    };

    return api;
  }

  // ═══════════════════════════ 7. Stage ═══════════════════════════

  /* 练习舞台的投影层：把「谱面 + 引擎游标」换算成音条的像素位置。
   * 全是纯函数、不碰 DOM，所以 node --test 能直接验证画面和引擎对不对得上，
   * 不用靠肉眼看截图。
   *
   * 三条硬约束（违反任何一条，画面就会开始骗人）：
   *
   *   1. 音条和琴键**共用** Stage.geometry 这一套音高几何。
   *      不是瀑布流一套坐标、键盘另一套坐标然后靠肉眼对齐。
   *
   *   2. 时间只有一个来源：引擎自己的状态（见 Stage.cursorMs）。
   *      requestAnimationFrame 只能画，不能推进；CSS animation 一律不参与走谱。
   *      等待模式引擎不动，画面就一帧都不许往前——这正是「等我按对」的含义。
   *
   *   3. 倍率只在 tick→毫秒那一步应用一次。
   *      节奏引擎的 state.timeMs 已经是缩放过的毫秒，画面再除一次
   *      就会出现「音条比判定慢一倍」这种查半天的错。
   */

  // 白键 46px、黑键 30px。黑键比 44px 窄是钢琴几何决定的
  // （相邻黑键中心只隔一个白键宽，再宽就互相压住），补偿在高度上：
  // 见 styles.css 的 .key--w / .key--b，白键在黑键下方留出 >=44px 完全不被遮挡。
  // 这是**琴键几何例外**，不是「所有控件都 44×44」的反例。
  var W = 46;
  var BW = 30;

  var Stage = {
    WHITE_W: W,
    BLACK_W: BW,

    /* 音高几何。键盘按它摆键，瀑布流按它摆音条，同一个函数，天然同轴。 */
    geometry: function (opts) {
      var o = opts || {};
      var lo = Math.max(Music.MIDI_MIN, o.lowMidi === undefined ? 48 : o.lowMidi);
      var hi = Math.min(Music.MIDI_MAX, o.highMidi === undefined ? lo + 29 : o.highMidi);
      var w = o.whiteWidth || W;
      var bw = o.blackWidth || BW;
      var keys = Music.keys().filter(function (k) { return k.midi >= lo && k.midi <= hi; });
      var whites = keys.filter(function (k) { return !k.black; });
      var base = whites.length ? whites[0].whiteIndex : 0;
      var lanes = {};
      keys.forEach(function (k) {
        var x, width;
        if (k.black) {
          // 黑键挂在它左边那个白键的右边界上，不是横向等距的第 n 格
          x = (k.whiteIndex - base + 1) * w - bw / 2;
          width = bw;
        } else {
          x = (k.whiteIndex - base) * w;
          width = w - 1;
        }
        lanes[k.midi] = { midi: k.midi, black: k.black, x: x, w: width, center: x + width / 2 };
      });
      return {
        lowMidi: lo,
        highMidi: hi,
        whiteWidth: w,
        blackWidth: bw,
        whiteCount: whites.length,
        width: whites.length * w,
        lanes: lanes,
        lane: function (midi) { return lanes[midi] || null; }
      };
    },

    /* 谱面音符 → 音条（毫秒域）。一次算好，不每帧重算整首曲子。 */
    bars: function (opts) {
      var o = opts || {};
      var score = o.score;
      var notes = o.notes || ((o.revision && o.revision.notes) || []);
      var speed = o.speed || 1;
      var list = (o.hand && o.hand !== 'both')
        ? notes.filter(function (n) { return n.hand === o.hand; })
        : notes.slice();
      return list.map(function (n) {
        // 起点走的是和 Adapter.rhythmTargets 完全同一条式子，
        // 所以同一个音符的音条起点与节奏目标毫秒逐个相等（有测试盯着）。
        var startMs = Math.round(Timing.scaledSeconds(
          Timing.tickToSeconds(score.tempo_map, score.ppq, n.start_tick), speed) * 1000);
        // 长度必须是 T(start+dur) − T(start)。跨变速点时 480 tick 不是一个固定时长，
        // 用「每 tick 恒定像素」画出来的音条会在变速处整段错位。
        var durMs = Math.round(Timing.spanSeconds(
          score.tempo_map, score.ppq, n.start_tick, n.duration_tick, speed) * 1000);
        return {
          id: n.id,
          pitch: n.pitch,
          hand: n.hand || 'unknown',
          startTick: n.start_tick,
          durationTick: n.duration_tick,
          // fixture 里写的力度值，只用来调透明度；这不是真琴测到的力度
          velocity: (typeof n.velocity === 'number') ? n.velocity : null,
          startMs: startMs,
          durMs: durMs,
          endMs: startMs + durMs
        };
      }).sort(function (a, b) { return (a.startMs - b.startMs) || (a.pitch - b.pitch); });
    },

    /* 可视窗口裁剪 + 像素坐标。触键线在底部（y = height），越靠上表示越晚弹。 */
    view: function (opts) {
      var o = opts || {};
      var geo = o.geometry;
      var cursorMs = o.cursorMs || 0;
      var lead = o.leadMs || 3000;
      var trail = o.trailMs || 400;
      var h = o.height || 300;
      var pxPerMs = h / lead;
      var visible = [];
      var culled = 0;
      var outOfRange = 0;
      (o.bars || []).forEach(function (b) {
        if (b.endMs < cursorMs - trail || b.startMs > cursorMs + lead) { culled += 1; return; }
        var lane = geo.lane(b.pitch);
        // 落在当前可见音域之外的音**单独计数**，由界面如实说出来，不是悄悄丢掉
        if (!lane) { outOfRange += 1; return; }
        var bottom = h - (b.startMs - cursorMs) * pxPerMs;   // 音头正好触线时 bottom = h
        var top = h - (b.endMs - cursorMs) * pxPerMs;
        visible.push({
          id: b.id, pitch: b.pitch, hand: b.hand, velocity: b.velocity,
          startMs: b.startMs, endMs: b.endMs, durMs: b.durMs,
          x: lane.x, w: lane.w, black: lane.black,
          top: top, height: bottom - top, bottom: bottom,
          hit: b.startMs <= cursorMs && cursorMs < b.endMs,
          past: b.endMs <= cursorMs
        });
      });
      return {
        cursorMs: cursorMs, pxPerMs: pxPerMs, height: h,
        leadMs: lead, trailMs: trail,
        visible: visible, culled: culled, outOfRange: outOfRange,
        total: (o.bars || []).length
      };
    },

    /* 舞台游标 = 唯一时间真源。它只**读**引擎状态，永远不推进任何东西。
     * 返回值里的 moving 决定画面允不允许插值：等待模式恒为 false。 */
    cursorMs: function (ctx) {
      var c = ctx || {};
      var eng = c.engine;
      var speed = c.speed || 1;
      var score = c.score;
      function msOfTick(tick) {
        if (!score) { return 0; }
        return Math.round(Timing.scaledSeconds(
          Timing.tickToSeconds(score.tempo_map, score.ppq, tick), speed) * 1000);
      }
      if (c.mode === 'demo') {
        return {
          ms: Math.max(0, c.demoElapsedMs || 0),
          source: 'demo-wall-clock',
          moving: !!c.demoRunning,
          loopEnd: null,
          totalMs: c.totalMs || null,
          note: '演示播放有自己的播放墙钟。它不是练习引擎，也不判定你弹得对不对。'
        };
      }
      if (!eng) {
        return { ms: 0, source: 'none', moving: false, loopEnd: null, totalMs: null,
          note: '还没有引擎，游标停在 0。' };
      }
      if (eng.kind === 'rhythm') {
        var s = eng.state;
        return {
          ms: s.timeMs,
          source: 'rhythm-engine-timeMs',
          moving: !!(s.running && !s.pausedByUser && !s.finished),
          loopEnd: eng.loopMs ? eng.loopMs.end : null,
          totalMs: eng.totalMs || null,
          note: '节奏模式直接读引擎自己的模拟时钟，画面不另设时钟。'
        };
      }
      if (eng.kind === 'wait') {
        var g = eng.group();
        var tick = g ? g.tick
          : (eng.groups.length ? eng.groups[eng.groups.length - 1].tick : 0);
        return {
          ms: msOfTick(tick),
          source: 'wait-engine-group-tick',
          moving: false,
          loopEnd: null,
          totalMs: null,
          note: '等待模式的游标就停在当前目标组上。没按齐，画面一帧都不会往前。'
        };
      }
      return { ms: 0, source: 'unknown-engine', moving: false, loopEnd: null, totalMs: null, note: '' };
    },

    /* 受控插值：只把两次引擎推进之间的画面补平，**不是**第二个走谱时钟。
     *   - 引擎没在走（等待 / 暂停 / 结束）→ 原样返回，一毫秒都不补。
     *   - 最多补 maxLeadMs（默认一个引擎 tick = 100ms）。补到头还没等到引擎，
     *     说明引擎卡住了，那就停在那儿等它，不能替它往前跑。
     *   - 绝不越过循环 B 点或总时长：回绕是引擎的事，画面不许自己绕。
     *   - 不倒退。
     */
    interpolate: function (opts) {
      var o = opts || {};
      var base = o.engineMs || 0;
      if (!o.moving) { return base; }
      var elapsed = o.nowMs - o.stampMs;
      if (typeof elapsed !== 'number' || !isFinite(elapsed) || elapsed < 0) { return base; }
      var max = (typeof o.maxLeadMs === 'number' && o.maxLeadMs >= 0) ? o.maxLeadMs : 100;
      var v = base + Math.min(elapsed, max);
      if (typeof o.loopEnd === 'number' && v > o.loopEnd) { v = o.loopEnd; }
      if (typeof o.totalMs === 'number' && o.totalMs > 0 && v > o.totalMs) { v = o.totalMs; }
      return v;
    },

    /* 当前所在 tempo 段的 BPM。顶栏要常驻显示它，而且要跟着游标走。 */
    bpmAt: function (score, tick) {
      var map = (score && score.tempo_map && score.tempo_map.length)
        ? score.tempo_map.slice() : [{ tick: 0, us_per_quarter: 500000 }];
      map.sort(function (a, b) { return a.tick - b.tick; });
      var seg = map[0];
      for (var i = 0; i < map.length; i++) { if (map[i].tick <= tick) { seg = map[i]; } }
      return {
        segmentTick: seg.tick,
        usPerQuarter: seg.us_per_quarter,
        bpm: Math.round(600000000 / seg.us_per_quarter) / 10,
        segments: map.length
      };
    },

    /* 缩放过的毫秒 → 谱面 tick。倍率在这里反算一次，调用处别再乘一遍。 */
    tickAtMs: function (score, ms, speed) {
      var t = Timing.secondsToTick(score.tempo_map, score.ppq, (ms / 1000) * (speed || 1));
      return (t === null) ? score.total_ticks : t;
    }
  };

  // ═══════════════════════ 7.5 Runtime ═══════════════════════

  /* 运行态生命周期：谁先停、停什么、定位之后落在什么状态。
   *
   * 做成"注入 IO 的纯编排"有一个具体理由：独立复核指出，用固定宽度的源码正则
   * 去看 stopTimer 附近有没有出现 stopStageFrames()，**既证明不了调用顺序，
   * 也证明不了清理真的执行了**——加一段注释就能让那种断言失效（确实发生了）。
   * 把顺序本身变成可执行对象之后，node --test 可以塞一个假 IO 进去，
   * 断言实际发生了哪些调用、按什么次序发生。
   *
   * 这一节不碰 DOM。
   */
  function createRuntime(io) {
    var gen = 0;
    var trace = [];

    function call(name) {
      trace.push(name);
      return io[name] ? io[name]() : undefined;
    }

    var api = {
      generation: function () { return gen; },
      trace: function () { return trace.slice(); },
      clearTrace: function () { trace = []; return api; },

      /* 只停时钟：定时器 + 绘制帧。
       * 代际号在**动手之前**就递增：clearInterval 拦不住已经排进队列的那一次回调，
       * 只有代际号能让它自己认出"我过期了"。 */
      stopClock: function () {
        gen += 1;
        call('clearTimer');
        call('cancelFrames');
        return gen;
      },

      /* 全停：时钟 + 已排程的声音 + 手上按着的键。
       * 释放一律走静默通道——这是系统清理，不该给用户记一次重按。 */
      stopAll: function () {
        api.stopClock();
        var cancelled = call('stopAudio');
        call('releaseHeldSilently');
        return { generation: gen, audioCancelled: cancelled || 0 };
      },

      /* 定位：先整个停干净 → 引擎真的跳过去 → 落地停在暂停位。
       * 顺序不能换：先跳后停会让旧 timer 在新位置上多推进一格。 */
      seek: function (apply) {
        var r = api.stopAll();
        trace.push('applySeek');
        apply();
        call('pauseIfRunning');
        return r;
      },

      /* 迟到回调的守卫。代际号和身份**两样都要**对得上：
       *   - 只看代际：同一代里换了引擎实例就漏了；
       *   - 只看身份：同一个引擎重启一轮，旧回调还会被放行。
       * 这是生产代码里真正被 setInterval 回调调用的那一个函数，不是它的副本。 */
      accepts: function (g, identity) {
        return g === gen && identity === io.currentIdentity();
      }
    };
    return api;
  }

  // ═══════════════════════════ 8. 产品领域核心 ═══════════════════════════

  // 模式注册表：UI 只负责展示与调度，规则和能力边界集中在这里。
  var MODE_CATALOG = [
    { id: 'wait', title: '等待练习', kind: 'practice', scoring: ['completion', 'wrong_notes'], loop: true, seek: true, duet: true, device: true },
    { id: 'rhythm', title: '节奏练习', kind: 'practice', scoring: ['pitch', 'timing', 'missed', 'extra'], loop: true, seek: true, duet: true, device: true },
    { id: 'keys', title: '认键训练', kind: 'training', scoring: ['completion', 'wrong_notes'], loop: false, seek: false, duet: false, device: false },
    { id: 'pedal', title: '踏板训练', kind: 'training', scoring: ['pedal'], loop: false, seek: false, duet: false, device: true },
    { id: 'duet', title: '双人合奏', kind: 'duet', scoring: ['individual', 'cooperation'], loop: true, seek: false, duet: true, device: false },
    { id: 'sight_reading', title: '视奏模式', kind: 'practice', scoring: ['pitch', 'timing', 'missed', 'extra'], loop: false, seek: false, duet: false, device: true },
    { id: 'demo', title: '演示播放', kind: 'demo', scoring: [], loop: false, seek: true, duet: false, device: false }
  ];

  function modeCatalog(id) {
    for (var i = 0; i < MODE_CATALOG.length; i++) {
      if (MODE_CATALOG[i].id === id) { return MODE_CATALOG[i]; }
    }
    return null;
  }

  function practiceEvent(type, data) {
    var e = data || {};
    return {
      type: type,
      id: e.id || null,
      pitch: typeof e.pitch === 'number' ? e.pitch : null,
      timeMs: typeof e.timeMs === 'number' ? e.timeMs : null,
      durationMs: typeof e.durationMs === 'number' ? e.durationMs : null,
      player: e.player || 'solo',
      source: e.source || 'screen',
      velocity: typeof e.velocity === 'number' ? e.velocity : null,
      pedal: e.pedal === true
    };
  }

  function scorePracticeEvents(cfg) {
    cfg = cfg || {};
    var targets = (cfg.targets || []).map(function (t, i) {
      return { id: t.id || ('target-' + i), pitch: t.pitch, atMs: t.atMs || 0,
        durationMs: t.durationMs == null ? null : t.durationMs, player: t.player || null,
        matched: false, input: null, timingMs: null, durationErrorMs: null };
    });
    var events = (cfg.events || []).map(function (e) { return practiceEvent(e.type, e); });
    var windowMs = typeof cfg.windowMs === 'number' ? cfg.windowMs : 180;
    var noteOns = events.filter(function (e) { return e.type === 'note_on'; });
    var matched = [], extra = [];
    noteOns.forEach(function (event) {
      var best = null;
      targets.forEach(function (target) {
        if (target.matched || target.pitch !== event.pitch) { return; }
        if (target.player && target.player !== 'shared' && target.player !== event.player) { return; }
        var err = event.timeMs - target.atMs;
        if (Math.abs(err) > windowMs) { return; }
        if (!best || Math.abs(err) < Math.abs(best.err)) { best = { target: target, err: err }; }
      });
      if (!best) { extra.push(event); return; }
      best.target.matched = true;
      best.target.input = event;
      best.target.timingMs = best.err;
      matched.push(best.target);
    });
    var missed = targets.filter(function (t) { return !t.matched; });
    var durationInputs = events.filter(function (e) { return e.type === 'note_off'; });
    matched.forEach(function (target) {
      if (target.durationMs == null || !target.input || target.input.id == null) { return; }
      var off = durationInputs.filter(function (e) { return e.id === target.input.id && e.pitch === target.pitch; })[0];
      if (off && off.timeMs != null && target.input.timeMs != null) {
        target.durationErrorMs = (off.timeMs - target.input.timeMs) - target.durationMs;
      }
    });
    var timingAbs = matched.map(function (t) { return Math.abs(t.timingMs); });
    var durationAbs = matched.filter(function (t) { return t.durationErrorMs != null; })
      .map(function (t) { return Math.abs(t.durationErrorMs); });
    var total = targets.length;
    var pitchScore = total ? Math.round(matched.length / total * 100) : null;
    var timingScore = matched.length ? Math.max(0, Math.round(100 - average(timingAbs) / Math.max(windowMs, 1) * 100)) : null;
    var durationScore = durationAbs.length ? Math.max(0, Math.round(100 - average(durationAbs) / 1000 * 100)) : null;
    var completion = total ? Math.round(matched.length / total * 100) : null;
    var scored = [pitchScore, timingScore, durationScore].filter(function (v) { return v != null; });
    return {
      version: cfg.version || 'scoring-v1',
      evidence: cfg.evidence || 'simulated',
      windowMs: windowMs,
      totals: { targets: total, matched: matched.length, missed: missed.length, extra: extra.length },
      dimensions: { pitch: pitchScore, timing: timingScore, duration: durationScore, completion: completion },
      total: scored.length ? Math.round(average(scored)) : null,
      matched: matched.map(function (t) { return { id: t.id, pitch: t.pitch, timingMs: t.timingMs, player: t.input.player }; }),
      missed: missed.map(function (t) { return { id: t.id, pitch: t.pitch, player: t.player }; }),
      extra: extra.map(function (e) { return { pitch: e.pitch, timeMs: e.timeMs, player: e.player }; }),
      note: total ? '分数由命中、时间偏差和可用的时值事件计算；不是专业演奏评级。' : '没有目标事件，不能生成成绩。'
    };
  }

  function average(values) {
    if (!values.length) { return 0; }
    return values.reduce(function (sum, value) { return sum + value; }, 0) / values.length;
  }

  function scoreDuet(cfg) {
    cfg = cfg || {};
    var players = ['A', 'B'];
    var result = {};
    players.forEach(function (player) {
      result[player] = scorePracticeEvents({
        targets: (cfg.targets || []).filter(function (t) { return !t.player || t.player === player; }),
        events: (cfg.events || []).filter(function (e) { return (e.player || 'solo') === player; }),
        windowMs: cfg.windowMs, version: cfg.version || 'scoring-v1', evidence: cfg.evidence
      });
    });
    var shared = (cfg.targets || []).filter(function (t) { return t.player === 'shared'; });
    var sharedScore = shared.length ? scorePracticeEvents({ targets: shared, events: cfg.events, windowMs: cfg.windowMs,
      version: cfg.version, evidence: cfg.evidence }) : null;
    var personal = players.map(function (p) { return result[p].total; }).filter(function (v) { return v != null; });
    var cooperation = sharedScore ? sharedScore.total : (personal.length ? Math.round(average(personal)) : null);
    return { version: cfg.version || 'scoring-v1', evidence: cfg.evidence || 'simulated',
      players: result, shared: sharedScore, cooperation: cooperation,
      total: cooperation == null ? null : Math.round((cooperation + (personal.length ? average(personal) : cooperation)) / 2),
      note: '双人结果分开保存个人表现与合作表现，不把两人的分数简单覆盖。' };
  }

  // ═══════════════════════════ 9. Adapter ═══════════════════════════

  var Adapter = {
    // 单点加载。UI 只从这里拿数据，不在渲染函数里塞常量。
    load: function () {
      if (typeof fetch !== 'function') {
        return Promise.resolve({ data: deepClone(EMBEDDED_CONTRACT), source: 'embedded', reason: '当前环境没有 fetch' });
      }
      return fetch('./product-contract.fixture.json', { cache: 'no-store' })
        .then(function (res) {
          if (!res.ok) { throw new Error('HTTP ' + res.status); }
          return res.json();
        })
        .then(function (data) { return { data: data, source: 'file' }; })
        .catch(function (err) {
          return {
            data: deepClone(EMBEDDED_CONTRACT),
            source: 'embedded',
            reason: (err && err.message) || String(err)
          };
        });
    },

    getScore: function (contract, id) {
      var list = contract.scores || [];
      for (var i = 0; i < list.length; i++) {
        if (list[i].id === id) { return list[i]; }
      }
      return null;
    },

    // 节奏模式的目标序列：由 revision 的音符按 tempo map 换算成毫秒
    rhythmTargets: function (score, revision, hand, speed) {
      var notes = (hand && hand !== 'both')
        ? revision.notes.filter(function (n) { return n.hand === hand; })
        : revision.notes;
      return notes.map(function (n) {
        var sec = Timing.tickToSeconds(score.tempo_map, score.ppq, n.start_tick);
        return { id: n.id, pitch: n.pitch, atMs: Math.round(Timing.scaledSeconds(sec, speed) * 1000) };
      }).sort(function (a, b) { return a.atMs - b.atMs; });
    }
  };

  // ═══════════════════════════ 导出 ═══════════════════════════

  var API = {
    SIM_NOTICE: SIM_NOTICE,
    Music: Music,
    Timing: Timing,
    buildGroups: buildGroups,
    analyzeHand: analyzeHand,
    createWaitEngine: createWaitEngine,
    createRhythmEngine: createRhythmEngine,
    createScoreStore: createScoreStore,
    Stage: Stage,
    createRuntime: createRuntime,
    MODE_CATALOG: MODE_CATALOG,
    modeCatalog: modeCatalog,
    practiceEvent: practiceEvent,
    scorePracticeEvents: scorePracticeEvents,
    scoreDuet: scoreDuet,
    Adapter: Adapter,
    EMBEDDED_CONTRACT: EMBEDDED_CONTRACT
  };

  if (typeof module !== 'undefined' && module.exports) { module.exports = API; }
  global.PianoApp = API;

  // 下面全部是浏览器 UI。Node 里 require 本文件不会执行到这里。
  if (typeof document === 'undefined') { return; }

  // ═══════════════════════════ 9. UI ═══════════════════════════

  var $ = function (id) { return document.getElementById(id); };

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = String(text); }
    return n;
  }

  function clear(node) { while (node && node.firstChild) { node.removeChild(node.firstChild); } }

  function chip(cls, text) { return el('span', 'chip ' + cls, text); }

  function kvRow(dl, k, v) {
    dl.appendChild(el('dt', null, k));
    var dd = el('dd', null);
    if (v && v.nodeType) { dd.appendChild(v); } else { dd.textContent = (v === null || v === undefined || v === '') ? '—' : String(v); }
    dl.appendChild(dd);
    return dd;
  }

  // ── 浏览器合成音：必须由真实点击解锁，且始终注明不是琴发声 ──
  // 已排程的节点全部登记在 nodes 里。演示播放会一次排完整段，
  // 如果不留句柄，暂停/重来/切曲之后旧声音会继续响，重复开始还会叠加。
  var Audio = {
    ctx: null,
    unlocked: false,
    nodes: [],
    supported: (typeof window !== 'undefined') && !!(window.AudioContext || window.webkitAudioContext),

    _track: function (osc, gain) {
      var entry = { osc: osc, gain: gain };
      Audio.nodes.push(entry);
      osc.onended = function () {
        var i = Audio.nodes.indexOf(entry);
        if (i >= 0) { Audio.nodes.splice(i, 1); }
        try { gain.disconnect(); } catch (e) { /* 已断开 */ }
      };
    },

    // 停掉所有已排程与正在发声的节点。暂停、重来、切曲、切模式、
    // 离开练习页、页面切后台都必须调它，光改按钮文案不算停。
    stopAll: function () {
      var list = Audio.nodes.slice();
      Audio.nodes.length = 0;
      var now = (Audio.ctx && Audio.ctx.currentTime) || 0;
      list.forEach(function (e) {
        try { e.gain.gain.cancelScheduledValues(now); } catch (x) { /* 忽略 */ }
        try { e.gain.gain.setValueAtTime(0, now); } catch (x) { /* 忽略 */ }
        try { e.osc.onended = null; } catch (x) { /* 忽略 */ }
        try { e.osc.stop(now); } catch (x) { /* 尚未 start 或已 stop */ }
        try { e.osc.disconnect(); } catch (x) { /* 忽略 */ }
        try { e.gain.disconnect(); } catch (x) { /* 忽略 */ }
      });
      return list.length;
    },

    pending: function () { return Audio.nodes.length; },

    unlock: function () {
      if (!Audio.supported) { return false; }
      try {
        var C = window.AudioContext || window.webkitAudioContext;
        if (!Audio.ctx) { Audio.ctx = new C(); }
        if (Audio.ctx.state === 'suspended') { Audio.ctx.resume(); }
        Audio.unlocked = true;
        return true;
      } catch (e) {
        Audio.supported = false;
        return false;
      }
    },
    tone: function (midi, seconds) {
      if (!Audio.unlocked || !Audio.ctx) { return false; }
      try {
        var t0 = Audio.ctx.currentTime;
        var osc = Audio.ctx.createOscillator();
        var gain = Audio.ctx.createGain();
        osc.type = 'triangle';
        osc.frequency.value = 440 * Math.pow(2, (midi - 69) / 12);
        gain.gain.setValueAtTime(0.0001, t0);
        gain.gain.exponentialRampToValueAtTime(0.16, t0 + 0.01);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + (seconds || 0.4));
        osc.connect(gain);
        gain.connect(Audio.ctx.destination);
        osc.start(t0);
        osc.stop(t0 + (seconds || 0.4) + 0.02);
        Audio._track(osc, gain);
        return true;
      } catch (e) { return false; }
    },
    // notes 里的 at / dur 已经是秒，并且已按练习速度换算过，这里不再除一次
    sequence: function (notes) {
      if (!Audio.unlocked || !Audio.ctx) { return false; }
      var base = Audio.ctx.currentTime + 0.03;
      notes.forEach(function (n) {
        try {
          var osc = Audio.ctx.createOscillator();
          var gain = Audio.ctx.createGain();
          var start = base + n.at;
          var dur = Math.max(0.12, n.dur);
          osc.type = 'triangle';
          osc.frequency.value = 440 * Math.pow(2, (n.pitch - 69) / 12);
          gain.gain.setValueAtTime(0.0001, start);
          gain.gain.exponentialRampToValueAtTime(0.13, start + 0.012);
          gain.gain.exponentialRampToValueAtTime(0.0001, start + dur);
          osc.connect(gain);
          gain.connect(Audio.ctx.destination);
          osc.start(start);
          osc.stop(start + dur + 0.02);
          Audio._track(osc, gain);
        } catch (e) { /* 单音失败不影响其它音 */ }
      });
      return true;
    }
  };

  // 把音频控制器挂到导出对象上：浏览器验收需要真实断言
  // "暂停之后还有没有已排程但没播的音"，光看源码字符串证明不了。
  API.Audio = Audio;

  // ── 全局 UI 状态 ──
  var S = {
    contract: null,
    source: '',
    sourceReason: '',
    screen: 'home',
    store: null,          // 当前工作台的 ScoreStore
    scoreId: null,
    zoom: 0.06,           // px per tick
    selection: null,      // {startTick, endTick}
    loop: null,           // {startTick, endTick}
    wbSpeed: 1,
    practice: {
      scoreId: null,
      mode: 'wait',
      hand: 'both',
      speed: 1,
      loopOn: false,
      engine: null,
      timer: null,
      // 竖屏默认给两个八度的局部键盘（C3–C5），再宽就只能横向拖，不好按
      kbdLow: 48,
      kbdSpan: 24,
      pedal: 0,
      demoStart: 0,
      keysQuiz: null,
      pedalStep: 0,
      // ── 舞台 ──
      bars: [],            // Stage.bars 的结果，建引擎时算一次，不每帧重算
      geo: null,           // Stage.geometry，琴键与音条共用
      raf: null,
      frameGen: 0,         // 帧代际号：切上下文后旧帧回调直接作废
      engineStampMs: 0,    // 引擎最后一次推进的墙钟时刻，仅供受控插值用
      demoRunning: false,
      demoT0: 0,
      demoTotalMs: 0,
      aiOpen: false,
      aiPausedByAi: false,
      duetPlayer: 'A',
      duetEvents: [],
      stageStats: { built: 0, reused: 0, frames: 0, visible: 0, total: 0,
        culled: 0, outOfRange: 0, cursorMs: 0, source: 'none' }
    },
    lesson: null
  };

  var SPEEDS = [0.5, 0.75, 1];

  // A–B 循环只在这两种模式里有意义：它们都有"目标序列"这个概念。
  // 演示播放是一次性播完、认键是随机出题、踏板是四步流程，都没有可回绕的目标序列。
  // 本轮不为它们新建循环播放能力，只是明确禁用并说明原因。
  var LOOP_MODES = ['wait', 'rhythm', 'sight_reading', 'duet'];
  function loopSupported(mode) { return LOOP_MODES.indexOf(mode) >= 0; }
  var LOOP_UNSUPPORTED_NOTE = {
    demo: '演示播放是把这一段完整放一遍，没有目标序列可回绕。',
    keys: '认键是随机出题，不按谱面时间轴走，循环没有意义。',
    pedal: '踏板课是固定的四步操作，不是可循环的乐句。'
  };

  // ── 屏幕切换 ──
  var SCREENS = ['home', 'library', 'workbench', 'practice', 'lessons', 'maint'];

  function show(name) {
    if (S.screen === 'practice' && name !== 'practice') {
      resetPracticeRuntime();      // 离开练习页，声音和定时器一起停
    }
    S.screen = name;
    SCREENS.forEach(function (s) {
      var node = $('screen-' + s);
      if (node) { node.hidden = (s !== name); }
    });
    var tabFor = (name === 'workbench') ? 'library' : name;
    Array.prototype.forEach.call($('tabs').querySelectorAll('button'), function (b) {
      if (b.dataset.screen === tabFor) { b.setAttribute('aria-current', 'page'); }
      else { b.removeAttribute('aria-current'); }
    });
    window.scrollTo(0, 0);
  }

  // ═════════════ 首页 ═════════════

  function renderHome() {
    var recent = $('homeRecent');
    clear(recent);
    var rec = (S.contract.recent_practice || [])[0];
    if (!rec) {
      var e = el('div', 'card');
      e.appendChild(el('div', 'empty', '还没有练习记录'));
      recent.appendChild(e);
    } else {
      var score = Adapter.getScore(S.contract, rec.score_id);
      var card = el('div', 'card');
      var head = el('div', 'card__head');
      head.appendChild(el('h2', 'card__title', score ? score.title : rec.score_id));
      head.appendChild(chip('chip--muted', rec.when));
      card.appendChild(head);
      var dl = el('dl', 'kv');
      kvRow(dl, '版本', rec.revision_id);
      kvRow(dl, '模式', rec.mode === 'wait' ? '等待模式' : rec.mode);
      kvRow(dl, '手别', rec.hand);
      kvRow(dl, '片段', rec.loop);
      card.appendChild(dl);
      var row = el('p', 'row');
      row.style.margin = '12px 0 0';
      var go = el('button', 'btn--primary', '继续练习');
      go.type = 'button';
      go.addEventListener('click', function () {
        S.practice.scoreId = rec.score_id;
        S.practice.mode = 'wait';
        S.practice.hand = rec.hand;
        openPractice();
      });
      row.appendChild(go);
      var open = el('button', 'btn--ghost btn--sm', '打开曲谱工作台');
      open.type = 'button';
      open.addEventListener('click', function () { openWorkbench(rec.score_id); });
      row.appendChild(open);
      card.appendChild(row);
      card.appendChild(el('p', 'note', rec.note));
      recent.appendChild(card);
    }

    var list = $('homeScores');
    clear(list);
    (S.contract.scores || []).forEach(function (sc) {
      list.appendChild(scoreItem(sc));
    });
  }

  function scoreItem(sc) {
    var item = el('div', 'item');
    var top = el('div', 'item__top');
    top.appendChild(el('span', 'item__title', sc.title));
    top.appendChild(chip('chip--muted', sc.difficulty));
    item.appendChild(top);
    var meta = el('div', 'item__meta');
    meta.appendChild(chip('chip--cyan', handLabel(sc.hands)));
    meta.appendChild(chip('chip--muted', sc.revisions.length + ' 个版本'));
    meta.appendChild(chip('chip--amber', sc.license));
    item.appendChild(meta);
    item.appendChild(el('p', 'note', sc.summary));
    var row = el('div', 'row row--tight');
    row.style.marginTop = '10px';
    var b1 = el('button', 'btn--sm', '打开工作台');
    b1.type = 'button';
    b1.addEventListener('click', function () { openWorkbench(sc.id); });
    var b2 = el('button', 'btn--sm btn--primary', '去练习');
    b2.type = 'button';
    b2.addEventListener('click', function () {
      S.practice.scoreId = sc.id;
      openPractice();
    });
    row.appendChild(b1);
    row.appendChild(b2);
    item.appendChild(row);
    return item;
  }

  function handLabel(h) {
    return h === 'R' ? '右手 R' : h === 'L' ? '左手 L' : h === 'both' ? '双手' : '未标注';
  }

  // ── 首页检索（全模拟） ──
  function runSearch(query) {
    var box = $('askResult');
    clear(box);
    var q = (query || '').trim();
    if (!q) {
      var warn = el('div', 'feedback feedback--warn', '先写一句你想找什么，再点检索。');
      box.appendChild(warn);
      return;
    }
    var demo = S.contract.search_demo;
    var card = el('div', 'card');
    card.style.marginTop = '12px';
    var head = el('div', 'card__head');
    head.appendChild(el('h3', 'card__title', '检索流程（模拟）'));
    head.appendChild(chip('chip--amber', '未联网 · 未调用模型'));
    card.appendChild(head);
    card.appendChild(el('p', 'note note--first', '你的问题：' + q));

    var steps = el('ol', 'steps');
    demo.steps.forEach(function (s) {
      var li = document.createElement('li');
      li.appendChild(el('strong', null, s.label));
      li.appendChild(el('div', 'note', s.detail));
      li.appendChild(el('div', 'note', '结果：' + s.result));
      steps.appendChild(li);
    });
    card.appendChild(steps);

    card.appendChild(el('h4', 'sect-title', '候选来源（模拟条目，均不可下载）'));
    demo.candidates.forEach(function (c) {
      var item = el('div', 'item');
      var top = el('div', 'item__top');
      top.appendChild(el('span', 'item__title', c.label));
      top.appendChild(chip(c.license_status === '待核查' ? 'chip--warn' : 'chip--warn', c.license_status));
      item.appendChild(top);
      var meta = el('div', 'item__meta');
      meta.appendChild(chip('chip--muted', c.hands));
      meta.appendChild(chip('chip--muted', c.key));
      meta.appendChild(chip('chip--muted', c.duration));
      item.appendChild(meta);
      item.appendChild(el('p', 'note', c.license_note));
      var b = el('button', 'btn--sm', '不可下载 · 查看原因');
      b.type = 'button';
      b.addEventListener('click', function () {
        var msg = el('div', 'feedback feedback--warn',
          '本原型没有联网能力，也没有这条来源的许可证据，因此不提供下载。真实实现里也只会在许可核实通过后才入库。');
        if (item.querySelector('.feedback')) { item.removeChild(item.querySelector('.feedback')); }
        item.appendChild(msg);
      });
      item.appendChild(b);
      card.appendChild(item);
    });

    card.appendChild(el('h4', 'sect-title', '可以改走的路'));
    var ul = el('ol', 'steps');
    demo.alternatives.forEach(function (a) {
      var li = document.createElement('li');
      li.textContent = a;
      ul.appendChild(li);
    });
    card.appendChild(ul);
    card.appendChild(el('p', 'note note--warn', demo.disclaimer));
    box.appendChild(card);
  }

  // ═════════════ 曲库 ═════════════

  var libFilter = { text: '', hand: 'all' };

  function renderLibrary() {
    var scores = (S.contract.scores || []).filter(function (sc) {
      if (libFilter.hand !== 'all') {
        if (libFilter.hand === 'both') { if (sc.hands !== 'both') { return false; } }
        else if (sc.hands !== libFilter.hand && sc.hands !== 'both') { return false; }
      }
      var t = libFilter.text.trim().toLowerCase();
      if (!t) { return true; }
      return [sc.title, sc.composer, sc.arranger, sc.difficulty, sc.summary]
        .join(' ').toLowerCase().indexOf(t) >= 0;
    });

    $('libCount').textContent = '共 ' + (S.contract.scores || []).length + ' 首 · 显示 ' + scores.length + ' 首';

    var list = $('libList');
    clear(list);
    if (!scores.length) {
      var box = el('div', 'card');
      var e = el('div', 'empty');
      e.appendChild(el('strong', null, '没有匹配的曲目'));
      e.appendChild(el('div', null, '本原型只有 3 个自制教学短段。搜索只在这几首里过滤，不会去网上找。'));
      box.appendChild(e);
      list.appendChild(box);
    } else {
      scores.forEach(function (sc) { list.appendChild(scoreItem(sc)); });
    }

    var imp = $('libImport');
    clear(imp);
    (S.contract.import_channels || []).forEach(function (ch) {
      imp.appendChild(importCard(ch));
    });
  }

  function importCard(ch) {
    var card = el('div', 'card');
    var head = el('div', 'card__head');
    head.appendChild(el('h3', 'card__title', ch.label));
    head.appendChild(chip(ch.status === '暂不支持' ? 'chip--warn' : 'chip--amber', ch.status));
    card.appendChild(head);
    card.appendChild(el('p', 'note note--first', ch.detail));

    if (ch.id === 'audio') {
      var dis = el('button', 'btn--sm', '选择音频文件');
      dis.type = 'button';
      dis.disabled = true;
      var row0 = el('div', 'row row--tight');
      row0.appendChild(dis);
      row0.appendChild(chip('chip--warn', '按钮不可用：本阶段不支持音频转谱'));
      card.appendChild(row0);
    } else {
      var input = document.createElement('input');
      input.type = 'file';
      input.accept = ch.id === 'midi' ? '.mid,.midi' : 'image/*';
      input.multiple = ch.id === 'image';
      input.className = 'sr-only';
      input.id = 'file-' + ch.id;
      var btn = el('button', 'btn--sm', ch.id === 'midi' ? '选择 MIDI 文件' : '选择图片');
      btn.type = 'button';
      btn.addEventListener('click', function () { input.click(); });
      var out = el('div', 'feedback feedback--info', '尚未选择文件。');
      input.addEventListener('change', function () {
        var names = Array.prototype.map.call(input.files || [], function (f) { return f.name; });
        if (!names.length) { out.textContent = '尚未选择文件。'; return; }
        // 关键：绝不读取内容、绝不上传、绝不显示"导入成功"
        out.className = 'feedback feedback--warn';
        out.textContent = '已选择 ' + names.length + ' 个文件：' + names.join('、')
          + '。文件内容没有被读取，也没有上传到任何地方。F1 未接通解析后端，因此这不是导入成功。';
      });
      var row = el('div', 'row row--tight');
      row.appendChild(btn);
      row.appendChild(input);
      card.appendChild(row);
      card.appendChild(out);
    }

    var det = el('details');
    det.appendChild(el('summary', null, '接通后会发生什么'));
    det.appendChild(el('p', 'note', ch.next));
    card.appendChild(det);
    return card;
  }

  // ═════════════ 工作台 ═════════════

  function openWorkbench(scoreId) {
    var sc = Adapter.getScore(S.contract, scoreId);
    if (!sc) { return; }
    S.scoreId = scoreId;
    S.store = createScoreStore(sc);
    S.selection = null;
    S.loop = null;
    S.wbSpeed = 1;
    show('workbench');
    renderWorkbench();
  }

  function currentScore() { return Adapter.getScore(S.contract, S.scoreId); }

  function renderWorkbench() {
    var sc = currentScore();
    var rev = S.store.current();
    $('wbTitle').textContent = sc.title;

    var dl = $('wbMeta');
    clear(dl);
    kvRow(dl, '作者', sc.composer);
    kvRow(dl, '来源', sc.source);
    kvRow(dl, '许可', sc.license);
    kvRow(dl, '当前版本', rev.id + '（' + rev.label + '）');
    kvRow(dl, 'PPQ', sc.ppq);
    kvRow(dl, '拍号', sc.meter_map[0].numerator + '/' + sc.meter_map[0].denominator);
    var totalSec = Timing.tickToSeconds(sc.tempo_map, sc.ppq, sc.total_ticks);
    kvRow(dl, '原速时长', Timing.fmtClock(totalSec));

    var bar = $('wbRevBar');
    clear(bar);
    S.store.revisions.forEach(function (r) {
      var c = chip(r.id === S.store.currentId() ? 'chip--cyan' : 'chip--muted',
        r.id + (r.id === S.store.currentId() ? ' · 当前' : ''));
      bar.appendChild(c);
    });

    renderRoll();
    renderSpeed();
    renderEdit();
    renderLocate();
  }

  function rollGeometry() {
    var sc = currentScore();
    var notes = S.store.notes();
    var pitches = notes.map(function (n) { return n.pitch; });
    var lo = Math.max(Music.MIDI_MIN, Math.min.apply(null, pitches) - 2);
    var hi = Math.min(Music.MIDI_MAX, Math.max.apply(null, pitches) + 2);
    return { sc: sc, notes: notes, lo: lo, hi: hi, rowH: 15, gutter: 46 };
  }

  function renderRoll() {
    var g = rollGeometry();
    var canvas = $('rollCanvas');
    clear(canvas);
    var rows = g.hi - g.lo + 1;
    var width = g.gutter + Math.max(320, g.sc.total_ticks * S.zoom) + 16;
    canvas.style.height = (rows * g.rowH) + 'px';
    canvas.style.width = width + 'px';

    for (var m = g.hi; m >= g.lo; m--) {
      var top = (g.hi - m) * g.rowH;
      var row = el('div', 'roll__row' + (Music.isBlack(m) ? ' roll__row--black' : ''));
      row.style.top = top + 'px';
      row.style.width = width + 'px';
      canvas.appendChild(row);
      var gut = el('div', 'roll__gutter', Music.name(m) + ' ' + m);
      gut.style.position = 'absolute';
      gut.style.top = top + 'px';
      canvas.appendChild(gut);
    }

    var ticksPerBar = Timing.tickToBarBeat(g.sc.meter_map, g.sc.ppq, 0).ticksPerBar;
    for (var t = 0; t <= g.sc.total_ticks; t += ticksPerBar) {
      var x = g.gutter + t * S.zoom;
      var line = el('div', 'roll__bar roll__bar--strong');
      line.style.left = x + 'px';
      canvas.appendChild(line);
      var lab = el('div', 'roll__barlabel', '第 ' + (t / ticksPerBar + 1) + ' 小节');
      lab.style.left = (x + 2) + 'px';
      canvas.appendChild(lab);
    }

    if (S.selection) {
      var sel = el('div', 'roll__sel');
      sel.style.left = (g.gutter + S.selection.startTick * S.zoom) + 'px';
      sel.style.width = Math.max(2, (S.selection.endTick - S.selection.startTick) * S.zoom) + 'px';
      canvas.appendChild(sel);
    }

    g.notes.forEach(function (n) {
      var b = el('button', 'roll__note' + (n.hand === 'L' ? ' roll__note--left' : ''));
      b.type = 'button';
      b.style.left = (g.gutter + n.start_tick * S.zoom) + 'px';
      b.style.width = Math.max(6, n.duration_tick * S.zoom - 1) + 'px';
      b.style.top = ((g.hi - n.pitch) * g.rowH) + 'px';
      b.title = n.id + ' ' + Music.name(n.pitch) + ' (MIDI ' + n.pitch + ')';
      b.setAttribute('aria-label', b.title);
      b.dataset.noteId = n.id;
      var pending = S.store.pending();
      if (pending && pending.note_id === n.id) { b.classList.add('roll__note--selected'); }
      var cur = S.store.current();
      if (cur.patch && cur.patch.note_id === n.id) { b.classList.add('roll__note--changed'); }
      b.addEventListener('click', function (ev) {
        ev.stopPropagation();
        selectNote(n.id);
      });
      canvas.appendChild(b);
    });

    $('wbZoom').textContent = '缩放 ' + S.zoom.toFixed(3) + ' px/tick';
    updateSelInfo();
  }

  // 在空白处拖动选一段 tick 区间
  var drag = null;
  function bindRollDrag() {
    var roll = $('roll');
    roll.addEventListener('pointerdown', function (ev) {
      if (ev.target.classList.contains('roll__note')) { return; }
      var g = rollGeometry();
      var rect = roll.getBoundingClientRect();
      var x = ev.clientX - rect.left + roll.scrollLeft - g.gutter;
      drag = { startTick: Math.max(0, Math.round(x / S.zoom)) };
      roll.setPointerCapture(ev.pointerId);
    });
    roll.addEventListener('pointermove', function (ev) {
      if (!drag) { return; }
      var g = rollGeometry();
      var rect = roll.getBoundingClientRect();
      var x = ev.clientX - rect.left + roll.scrollLeft - g.gutter;
      var t = Math.max(0, Math.min(g.sc.total_ticks, Math.round(x / S.zoom)));
      var a = Math.min(drag.startTick, t);
      var b = Math.max(drag.startTick, t);
      if (b - a >= 20) {
        S.selection = { startTick: a, endTick: b };
        renderRoll();
      }
    });
    roll.addEventListener('pointerup', function () { drag = null; });
    roll.addEventListener('pointercancel', function () { drag = null; });
  }

  function selectNote(noteId) {
    var sc = currentScore();
    var demo = sc.edit_demo;
    var n = S.store.notes().filter(function (x) { return x.id === noteId; })[0];
    if (!n) { return; }
    S.selection = { startTick: n.start_tick, endTick: n.start_tick + n.duration_tick };
    // 选中音符时给出内置的示例建议；只有 fixture 里指定的那个音符有预设目标
    var to = (demo && demo.note_id === noteId) ? demo.to : (n.pitch + 1);
    var res = S.store.propose({
      noteId: noteId,
      field: 'pitch',
      to: to,
      reason: (demo && demo.note_id === noteId) ? demo.reason : '演示用：把这个音升高一个半音。',
      uncertainty: (demo && demo.note_id === noteId) ? demo.uncertainty : '原型内置示例，不是模型建议。'
    });
    if (!res.ok) {
      S.store.discard();
      renderRoll();
      renderEdit(res.reason);
      return;
    }
    renderRoll();
    renderEdit();
  }

  function updateSelInfo() {
    var sc = currentScore();
    var info = $('wbSelInfo');
    if (!S.selection) {
      info.textContent = '还没有选区。拖动可以选一段，或点一个音符块。';
      return;
    }
    var a = Timing.tickToBarBeat(sc.meter_map, sc.ppq, S.selection.startTick);
    var b = Timing.tickToBarBeat(sc.meter_map, sc.ppq, S.selection.endTick);
    var secA = Timing.tickToSeconds(sc.tempo_map, sc.ppq, S.selection.startTick);
    var secB = Timing.tickToSeconds(sc.tempo_map, sc.ppq, S.selection.endTick);
    info.textContent = '选区 [' + S.selection.startTick + ', ' + S.selection.endTick + ') tick'
      + ' · 第 ' + a.bar + ' 小节第 ' + a.beat + ' 拍 → 第 ' + b.bar + ' 小节第 ' + b.beat + ' 拍'
      + ' · 原速 ' + Timing.fmtClock(secA) + ' → ' + Timing.fmtClock(secB)
      + (S.loop ? ' · 已设为循环 A–B' : '');
  }

  function renderSpeed() {
    var seg = $('wbSpeed');
    clear(seg);
    SPEEDS.forEach(function (v) {
      var b = el('button', null, (v * 100) + '%');
      b.type = 'button';
      b.setAttribute('aria-pressed', String(v === S.wbSpeed));
      b.addEventListener('click', function () {
        S.wbSpeed = v;
        renderSpeed();
      });
      seg.appendChild(b);
    });
    var sc = currentScore();
    var total = Timing.tickToSeconds(sc.tempo_map, sc.ppq, sc.total_ticks);
    $('wbSpeedInfo').textContent = '倍率作用在 tempo map 的每一段上，不是换成一个固定 BPM。'
      + '原速 ' + Timing.fmtClock(total) + '，' + (S.wbSpeed * 100) + '% 速度下 '
      + Timing.fmtClock(Timing.scaledSeconds(total, S.wbSpeed)) + '。tick 不变，只有播放时长变。';
  }

  function renderEdit(errorText) {
    var box = $('wbEdit');
    clear(box);
    var pending = S.store.pending();
    var cur = S.store.current();

    if (errorText) {
      box.appendChild(el('div', 'feedback feedback--warn', errorText));
    }

    if (!pending) {
      var e = el('div', 'empty');
      e.appendChild(el('strong', null, '先在 piano roll 上点一个音符'));
      e.appendChild(el('div', null, '点中的音符会给出一条内置的修改建议，然后可以看前后对比、确认或撤销。'));
      box.appendChild(e);
    } else {
      var dl = el('dl', 'kv');
      kvRow(dl, 'note ID', pending.note_id);
      kvRow(dl, '操作', pending.op);
      kvRow(dl, '基线版本', pending.base_revision);
      kvRow(dl, '范围', pending.scope_note);
      box.appendChild(dl);

      var diff = el('div', 'diff');
      var before = el('div', 'diff__box diff__box--before');
      before.appendChild(el('span', 'diff__label', '修改前'));
      before.appendChild(el('span', 'diff__val', pending.before_name + '（MIDI ' + pending.before + '）'));
      var after = el('div', 'diff__box diff__box--after');
      after.appendChild(el('span', 'diff__label', '修改后'));
      after.appendChild(el('span', 'diff__val', pending.after_name + '（MIDI ' + pending.after + '）'));
      diff.appendChild(before);
      diff.appendChild(after);
      box.appendChild(diff);

      box.appendChild(el('p', 'note', '理由：' + pending.reason + '　不确定项：' + pending.uncertainty));

      var listen = el('div', 'row row--tight');
      listen.style.marginTop = '10px';
      if (!Audio.supported) {
        var nb = el('button', 'btn--sm', '试听前后');
        nb.type = 'button';
        nb.disabled = true;
        listen.appendChild(nb);
        listen.appendChild(chip('chip--warn', '这个浏览器没有 Web Audio，试听不可用'));
      } else if (!Audio.unlocked) {
        var unlock = el('button', 'btn--sm', '开启浏览器声音');
        unlock.type = 'button';
        unlock.addEventListener('click', function () {
          Audio.unlock();
          renderEdit();
        });
        listen.appendChild(unlock);
        listen.appendChild(chip('chip--muted', '需要你点一下才能出声（浏览器规则）'));
      } else {
        var b1 = el('button', 'btn--sm', '听修改前');
        b1.type = 'button';
        b1.addEventListener('click', function () { Audio.tone(pending.before, 0.6); });
        var b2 = el('button', 'btn--sm', '听修改后');
        b2.type = 'button';
        b2.addEventListener('click', function () { Audio.tone(pending.after, 0.6); });
        listen.appendChild(b1);
        listen.appendChild(b2);
        listen.appendChild(chip('chip--cyan', '这是浏览器合成音，不是钢琴发声'));
      }
      box.appendChild(listen);

      var act = el('div', 'row row--tight');
      act.style.marginTop = '12px';
      var ok = el('button', 'btn--primary', '确认，生成新版本');
      ok.type = 'button';
      ok.addEventListener('click', function () {
        var r = S.store.confirm();
        if (!r.ok) { renderEdit(r.reason); return; }
        renderWorkbench();
        $('wbEdit').appendChild(el('div', 'feedback feedback--ok',
          '已生成 ' + r.revision.id + '：' + r.revision.label + '。旧版本没有被删除。'));
      });
      var cancel = el('button', 'btn--sm', '放弃这条建议');
      cancel.type = 'button';
      cancel.addEventListener('click', function () {
        S.store.discard();
        renderRoll();
        renderEdit();
      });
      act.appendChild(ok);
      act.appendChild(cancel);
      box.appendChild(act);
    }

    // 撤销区永远可见，说明当前版本链
    var undoBox = el('div', 'row row--tight');
    undoBox.style.marginTop = '14px';
    var undo = el('button', 'btn--sm', '撤销：回到上一版本');
    undo.type = 'button';
    undo.disabled = !cur.parent;
    undo.addEventListener('click', function () {
      var r = S.store.undo();
      renderWorkbench();
      $('wbEdit').appendChild(el('div', r.ok ? 'feedback feedback--ok' : 'feedback feedback--warn',
        r.ok ? ('已回到 ' + r.to + '。' + r.note) : r.reason));
    });
    undoBox.appendChild(undo);
    if (!cur.parent) { undoBox.appendChild(chip('chip--muted', '当前已是最早版本，没有父版本可回')); }
    box.appendChild(undoBox);

    var hist = el('details');
    hist.appendChild(el('summary', null, '版本历史（' + S.store.revisions.length + ' 个）'));
    var ul = el('ol', 'steps');
    S.store.revisions.forEach(function (r) {
      var li = document.createElement('li');
      li.appendChild(el('strong', null, r.id + (r.id === S.store.currentId() ? '（当前）' : '')));
      li.appendChild(el('div', 'note', (r.label || '') + (r.parent ? '　父版本 ' + r.parent : '　根版本')));
      ul.appendChild(li);
    });
    hist.appendChild(ul);
    hist.appendChild(el('p', 'note', '撤销不会删除任何版本，只是把"当前"这个引用切回父版本。'));
    box.appendChild(hist);
  }

  function renderLocate() {
    var box = $('wbLocate');
    clear(box);
    var sc = currentScore();
    var total = Timing.tickToSeconds(sc.tempo_map, sc.ppq, sc.total_ticks);

    box.appendChild(el('p', 'note note--first',
      '一句「4 分钟这里音高不对」不能直接改谱：先要确定说的是原速的 4:00，还是当前练习速度下播放到的 4:00。'
      + '这两个是不同的 tick。'));

    var label = el('label', 'field', '输入一个时间（mm:ss）');
    label.setAttribute('for', 'locateInput');
    box.appendChild(label);
    var input = document.createElement('input');
    input.type = 'text';
    input.id = 'locateInput';
    input.value = '4:00';
    box.appendChild(input);

    var row = el('div', 'row row--tight');
    row.style.marginTop = '10px';
    var btn = el('button', 'btn--sm', '定位');
    btn.type = 'button';
    row.appendChild(btn);
    box.appendChild(row);

    var out = el('div');
    box.appendChild(out);

    btn.addEventListener('click', function () {
      clear(out);
      var m = /^(\d+):(\d{1,2}(?:\.\d+)?)$/.exec(input.value.trim());
      if (!m) {
        out.appendChild(el('div', 'feedback feedback--warn', '时间格式看不懂，用 mm:ss，例如 0:03 或 4:00。'));
        return;
      }
      var seconds = parseInt(m[1], 10) * 60 + parseFloat(m[2]);
      var card = el('div', 'card');
      card.style.marginTop = '10px';
      card.appendChild(el('h4', 'card__title', '两个定位候选'));

      // 候选一：原速时间轴
      var c1 = el('div', 'diff__box');
      c1.style.marginTop = '8px';
      c1.appendChild(el('span', 'diff__label', '候选一 · 按原速时间轴'));
      var t1 = Timing.secondsToTick(sc.tempo_map, sc.ppq, seconds);
      if (t1 === null || t1 > sc.total_ticks) {
        c1.appendChild(el('span', 'diff__val', '超出范围'));
        c1.appendChild(el('p', 'note', '这首自制短段原速只有 ' + Timing.fmtClock(total)
          + '，没有 ' + input.value + ' 这个位置。不会硬找一个 tick 出来。'));
      } else {
        var bb1 = Timing.tickToBarBeat(sc.meter_map, sc.ppq, t1);
        c1.appendChild(el('span', 'diff__val', 'tick ' + t1 + ' · 第 ' + bb1.bar + ' 小节第 ' + bb1.beat + ' 拍'));
      }
      card.appendChild(c1);

      // 候选二：当前练习速度下听到的时间
      var c2 = el('div', 'diff__box');
      c2.style.marginTop = '8px';
      c2.appendChild(el('span', 'diff__label', '候选二 · 按当前 ' + (S.wbSpeed * 100) + '% 练习速度'));
      var origSeconds = seconds * S.wbSpeed;
      var t2 = Timing.secondsToTick(sc.tempo_map, sc.ppq, origSeconds);
      if (t2 === null || t2 > sc.total_ticks) {
        c2.appendChild(el('span', 'diff__val', '超出范围'));
        c2.appendChild(el('p', 'note', (S.wbSpeed * 100) + '% 速度下全曲也只有 '
          + Timing.fmtClock(Timing.scaledSeconds(total, S.wbSpeed)) + '。'));
      } else {
        var bb2 = Timing.tickToBarBeat(sc.meter_map, sc.ppq, t2);
        c2.appendChild(el('span', 'diff__val', 'tick ' + t2 + ' · 第 ' + bb2.bar + ' 小节第 ' + bb2.beat + ' 拍'));
      }
      card.appendChild(c2);

      card.appendChild(el('p', 'note',
        '真实实现里还要考虑重复展开位置与速度切换历史。没有上下文时给两个候选让人选，不凭一句话改整首。'));
      out.appendChild(card);
    });
  }

  // ═════════════ 练习 ═════════════

  function openPractice() {
    if (!S.practice.scoreId) { S.practice.scoreId = (S.contract.scores[0] || {}).id; }
    resetPracticeRuntime();
    buildEngine();                 // 曲库"去练习"会换 scoreId，必须重建，不能沿用旧 engine
    show('practice');
    renderPractice();
  }

  function practiceScore() { return Adapter.getScore(S.contract, S.practice.scoreId); }
  function practiceRevision() {
    var sc = practiceScore();
    return sc.revisions[sc.revisions.length - 1];
  }

  /* 「停」是一件事，不是两件：定时器和绘制帧一起停。
   * 分开写迟早会出现"时钟停了画面还在动"或者反过来。 */
  /* 真实 IO。编排在 createRuntime 里（第 7.5 节，可在 Node 里跑），
   * 这里只负责把它接到浏览器的东西上。 */
  var RT = createRuntime({
    clearTimer: function () {
      if (S.practice.timer !== null) {
        clearInterval(S.practice.timer);
        S.practice.timer = null;
      }
      S.practice.demoRunning = false;
    },
    cancelFrames: function () { stopStageFrames(); },
    stopAudio: function () { return Audio.stopAll(); },
    releaseHeldSilently: function () { releaseAllHeld(); },
    pauseIfRunning: function () {
      var eng = S.practice.engine;
      if (eng && eng.kind === 'rhythm' && eng.state.running && !eng.state.pausedByUser) {
        eng.pauseByUser();     // 不留"在跑但没有时钟"的引擎
      }
    },
    // 迟到回调要比对的身份就是引擎实例本身
    currentIdentity: function () { return S.practice.engine; }
  });

  function stopTimer() { return RT.stopClock(); }

  /* 一个统一的"停下来"：定时器、已排程的声音、屏幕上按着的键，一起清。
   * 暂停 / 重来 / 切曲 / 切模式 / 切手别 / 切速度 / 离开练习页 / 页面切后台
   * 全部走这里，避免出现"文案说停了、声音还在响"。 */
  function resetPracticeRuntime() {
    // 顺序（时钟 → 声音 → 按住的键）由 createRuntime 编排，那里有对应的控制流测试。
    var r = RT.stopAll();
    lastWrong = null;
    return r.audioCancelled;
  }

  // 逐键 noteOff，让引擎和界面回到同一个"什么都没按"的状态
  function releaseAllHeld() {
    var eng = S.practice.engine;
    uiHeld = {};
    if (!eng) { return; }
    // 优先用"静默释放"：这是系统清理，不该给用户记一次重按（retries）。
    if (typeof eng.releaseAllSilently === 'function') {
      eng.releaseAllSilently();
      return;
    }
    if (eng.state && eng.state.held) {
      Object.keys(eng.state.held).forEach(function (k) {
        if (typeof eng.noteOff === 'function') { eng.noteOff(Number(k)); }
      });
    }
  }

  // 节奏模式的模拟时钟。**只此一处创建**，创建前先停掉旧的，
  // 保证任何时候都只有一个 timer；恢复播放走的也是它。
  function startRhythmTimer() {
    stopTimer();
    var p = S.practice;
    if (p.mode !== 'rhythm' && p.mode !== 'sight_reading' && p.mode !== 'duet' || !p.engine) { return null; }
    // 把这一轮的身份**捕获进闭包**：代际号 + 引擎实例本身。
    // 迟到的旧回调两样都对不上，直接返回，绝不碰新引擎、也不重绘。
    var gen = RT.generation();
    var eng = p.engine;
    p.engineStampMs = Date.now();
    p.timer = setInterval(function () {
      if (!RT.accepts(gen, eng)) { return; }
      eng.advance(RHYTHM_TICK_MS);
      // 插值只补"引擎上次推进到现在"这段空档，所以每次推进都要重新盖时间戳
      S.practice.engineStampMs = Date.now();
      if (eng.state.finished) { stopTimer(); }
      renderPractice();
    }, RHYTHM_TICK_MS);
    startStageFrames();          // rAF 只画，不推进；先有 timer 再起帧
    return p.timer;
  }

  /* 定位的统一生命周期。
   *
   * 上一版把"跳过去"只写成了改引擎里的一个数字，旧 timer、已排程的声音、
   * 屏幕上按着的键全都留在原地 —— 独立复核的运行探针抓到定位之后
   * timer=1、held=1、待停止振荡器=1。
   *
   * 现在的策略是**明确的**：定位先把运行态整个清干净，落地后停在暂停位，
   * 由用户再按一次「继续」。不做"原来在跑就自动接着跑"——那会在拖动滑块的
   * 每一帧里反复销毁重建 timer，也说不清用户到底看到的是哪一次的计时。
   *
   * 清理走 resetPracticeRuntime()：它是**静默**释放，不给用户记重按次数；
   * 等待模式因此不会把旧的按住状态带进新目标组（held 被清空，
   * 新目标只能靠真正的新 NoteOn 满足）。
   */
  function seekRuntime(apply) {
    var eng = S.practice.engine;
    if (!eng) { return null; }
    RT.seek(function () { apply(eng); });
    lastWrong = null;
    S.practice.engineStampMs = Date.now();
    return eng;
  }

  var SEEK_PAUSE_NOTE = '（定位会停下来：正在响的声音和按住的键都清掉了。按「继续」或「开始」再走。）';

  // 练习上下文指纹。任何一项变了都必须重建 engine，
  // 否则曲库点"去练习"换了 scoreId，跑的还是上一首的目标。
  function practiceCtxKey() {
    var p = S.practice;
    var sc = Adapter.getScore(S.contract, p.scoreId);
    var rev = sc ? sc.revisions[sc.revisions.length - 1] : null;
    var lp = activeLoop();
    return [p.scoreId, rev ? rev.id : '-', p.mode, p.hand, p.speed,
      p.loopOn ? '1' : '0', lp ? lp.startTick : '-', lp ? lp.endTick : '-'].join('|');
  }

  function ensureEngine() {
    var key = practiceCtxKey();
    if (S.practice.ctxKey !== key) {
      buildEngine();
    }
  }

  // 循环区间绑定曲目与版本：换一首曲子，上一首的选区不跟着跑过去
  function activeLoop() {
    var lp = S.loop;
    if (!lp) { return null; }
    var sc = Adapter.getScore(S.contract, S.practice.scoreId);
    var rev = sc ? sc.revisions[sc.revisions.length - 1] : null;
    if (!sc || lp.scoreId !== sc.id) { return null; }
    if (rev && lp.revisionId && lp.revisionId !== rev.id) { return null; }
    return lp;
  }

  function renderPractice() {
    ensureEngine();                // 结构性兜底：上下文对不上就重建
    var sel = $('prScoreSel');
    if (sel.options.length !== (S.contract.scores || []).length) {
      clear(sel);
      (S.contract.scores || []).forEach(function (sc) {
        var o = el('option', null, sc.title);
        o.value = sc.id;
        sel.appendChild(o);
      });
    }
    sel.value = S.practice.scoreId;
    $('prScore').textContent = practiceScore().title;

    Array.prototype.forEach.call($('prMode').querySelectorAll('button'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.mode === S.practice.mode));
    });
    Array.prototype.forEach.call($('prHand').querySelectorAll('button'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.hand === S.practice.hand));
    });

    var sp = $('prSpeed');
    clear(sp);
    SPEEDS.forEach(function (v) {
      var b = el('button', null, (v * 100) + '%');
      b.type = 'button';
      b.setAttribute('aria-pressed', String(v === S.practice.speed));
      b.addEventListener('click', function () { S.practice.speed = v; buildEngine(); renderPractice(); });
      sp.appendChild(b);
    });

    var supported = loopSupported(S.practice.mode);
    var lp = supported ? activeLoop() : null;
    var loopLive = S.practice.loopOn && !!lp;
    $('btnPrLoop').textContent = '循环：' + (loopLive ? '开' : '关');
    $('btnPrLoop').setAttribute('aria-pressed', String(loopLive));
    $('btnPrLoop').disabled = !supported || !lp;
    if (!supported) {
      $('prLoopInfo').textContent = '当前模式不支持循环（只有等待模式和节奏模式支持）。'
        + (LOOP_UNSUPPORTED_NOTE[S.practice.mode] || '');
    } else if (!S.loop) {
      $('prLoopInfo').textContent = '未设循环区间（在工作台里选一段后设置）';
    } else if (!lp) {
      var owner = Adapter.getScore(S.contract, S.loop.scoreId);
      $('prLoopInfo').textContent = '选区属于《' + (owner ? owner.title : S.loop.scoreId)
        + '》的 ' + S.loop.revisionId + '，不会跟着套到当前曲目上。';
    } else {
      // 只有引擎**确实**拿到了循环才敢说"真回绕"。
      // 退化选区（换算成毫秒后 start==end）会被引擎静默降级成不循环，
      // 这时界面不能还在承诺回绕。
      var eng = S.practice.engine;
      var engineLooping = !!(eng && (eng.loopMs || eng.loop));
      $('prLoopInfo').textContent = '循环 [' + lp.startTick + ', ' + lp.endTick + ') tick'
        + (loopLive && engineLooping ? '（真回绕：跑到 B 点回到 A 点）'
          : loopLive ? '（选区在这首曲子上换算后长度为 0，已降级为不循环）'
            : '（已设置，未开启）');
    }

    // appbar 高度会随字号/折行变，sticky 的顶条要贴在它下面，所以按实测值写
    var ab = document.querySelector('.appbar');
    if (ab) {
      document.documentElement.style.setProperty('--appbar-h', ab.offsetHeight + 'px');
    }

    var hi = S.practice.handInfo;
    $('prHandNote').textContent = (hi && hi.unknown)
      ? ('这首曲子有 ' + hi.unknown + ' / ' + hi.total
        + ' 个音符没有标注左右手（hand=unknown）。选单手时它们不算目标，'
        + '也没有被删掉——切回「双手」就能看到全部。不猜手别。')
      : '';

    renderStageBar();
    renderPracticeEvidence();
    renderModePanel();
    renderNowRow();
    renderSeekRow();
    renderAiPanel();
    renderMini();
    renderKeyboard();
    paintStage();
    followCurrentTarget();      // 只在目标真的看不见时才横向拖
    renderStats();
  }

  // ── 练习舞台（F1.5）──────────────────────────────────────────
  //
  // 舞台只做一件事：把引擎的状态画出来。它不判定、不推进、不发声。
  // 时间来自 Stage.cursorMs（引擎自己的状态），插值来自 Stage.interpolate，
  // 两者都是 Node 里可直接断言的纯函数——画面和引擎对不上会被测试抓到。

  // 节奏模式模拟时钟的步长。插值最多补这么多，补完还没等到引擎就停下等它。
  var RHYTHM_TICK_MS = 100;

  function stageDefaults() {
    return (S.contract && S.contract.stage_defaults) || { lead_ms: 3000, trail_ms: 400 };
  }

  // 键盘几何：琴键和音条共用。范围没变就复用，不每帧重算 88 个键。
  function stageGeo() {
    var p = S.practice;
    var lo = Math.max(Music.MIDI_MIN, p.kbdLow);
    var hi = Math.min(Music.MIDI_MAX, lo + p.kbdSpan);
    if (!p.geo || p.geo.lowMidi !== lo || p.geo.highMidi !== hi) {
      p.geo = Stage.geometry({ lowMidi: lo, highMidi: hi });
    }
    return p.geo;
  }

  // 引擎游标。演示播放有自己的播放墙钟，Stage.cursorMs 会把来源标出来。
  function stageCursor() {
    var p = S.practice;
    return Stage.cursorMs({
      engine: p.engine,
      mode: p.mode,
      score: practiceScore(),
      speed: p.speed,
      demoElapsedMs: p.demoRunning ? (Date.now() - p.demoT0) : (p.demoElapsedMs || 0),
      demoRunning: !!p.demoRunning,
      totalMs: p.demoTotalMs || 0
    });
  }

  // 画面游标 = 引擎游标 + 受控插值。演示模式本来就是墙钟，不用再补。
  function drawCursor() {
    var p = S.practice;
    var cur = stageCursor();
    if (p.mode === 'demo') { return cur; }
    var ms = Stage.interpolate({
      engineMs: cur.ms,
      moving: cur.moving,
      nowMs: Date.now(),
      stampMs: p.engineStampMs || Date.now(),
      maxLeadMs: RHYTHM_TICK_MS,
      loopEnd: cur.loopEnd,
      totalMs: cur.totalMs
    });
    return {
      ms: ms, engineMs: cur.ms, source: cur.source, moving: cur.moving,
      loopEnd: cur.loopEnd, totalMs: cur.totalMs, note: cur.note
    };
  }

  /* 音条节点池：同一个音符始终复用同一个 div，离开可视窗口就从 DOM 摘掉。
   * 所以 DOM 里的节点数等于可视音条数，不是整首曲子的音符数，
   * 每帧也不会重建任何东西。stageStats 把这件事量化出来，供浏览器实测断言。 */
  var barPool = {};

  function resetBarPool() {
    var box = $('prBars');
    if (box) { clear(box); }
    barPool = {};
    S.practice.stageStats = {
      built: 0, reused: 0, frames: 0,
      visible: 0, total: 0, culled: 0, outOfRange: 0,
      cursorMs: 0, source: 'none'
    };
  }

  function paintStage() {
    var p = S.practice;
    var flow = $('prFlow');
    var box = $('prBars');
    if (!flow || !box) { return null; }
    // 舞台被藏起来（窄屏进了 AI 独立区）时不画：高度为 0，画出来的坐标没有意义
    if (!flow.clientHeight) { return null; }

    var geo = stageGeo();
    $('prTrack').style.width = geo.width + 'px';

    var cur = drawCursor();
    var sd = stageDefaults();
    var v = Stage.view({
      bars: p.bars || [],
      geometry: geo,
      cursorMs: cur.ms,
      leadMs: sd.lead_ms,
      trailMs: sd.trail_ms,
      height: flow.clientHeight || 210
    });

    var seen = {};
    v.visible.forEach(function (b) {
      var node = barPool[b.id];
      if (!node) {
        node = el('div', 'bar');
        node.dataset.bar = b.id;
        node.dataset.pitch = String(b.pitch);
        barPool[b.id] = node;
        p.stageStats.built += 1;
      } else {
        p.stageStats.reused += 1;
      }
      if (!node.parentNode) { box.appendChild(node); }
      node.className = 'bar bar--' + (b.hand === 'L' ? 'L' : (b.hand === 'R' ? 'R' : 'unknown'))
        + (b.black ? ' bar--black' : '')
        + (b.hit ? ' bar--hit' : '')
        + (b.past ? ' bar--past' : '');
      node.style.left = b.x + 'px';
      node.style.width = b.w + 'px';
      node.style.top = b.top + 'px';
      // 极短的音也得看得见：视觉最小 5px。真实时长写在 title 里，不改数据本身。
      node.style.height = Math.max(5, b.height) + 'px';
      node.dataset.ms = String(b.durMs);
      node.title = Music.name(b.pitch) + ' · ' + b.durMs + 'ms'
        + (b.hand === 'unknown' ? ' · 未标注左右手' : '');
      seen[b.id] = true;
    });

    Object.keys(barPool).forEach(function (id) {
      var n = barPool[id];
      if (!seen[id] && n.parentNode) { n.parentNode.removeChild(n); }
    });

    p.stageStats.frames += 1;
    p.stageStats.visible = v.visible.length;
    p.stageStats.total = v.total;
    p.stageStats.culled = v.culled;
    p.stageStats.outOfRange = v.outOfRange;
    p.stageStats.cursorMs = cur.ms;
    p.stageStats.source = cur.source;

    // 落在可见音域外的音必须说出来，不是画不出来就当没有
    var note = $('prRange');
    if (note) {
      note.textContent = v.outOfRange
        ? ('还有 ' + v.outOfRange + ' 个音在当前可见音域外——左右拖动琴键，或点上面的 88 键总览。')
        : '';
    }
    return v;
  }

  /* 把局部键盘挪到这首曲子真正用到的音域上。
   * 不做这一步，默认的 C3–C5 在很多曲子上一个目标都看不见——
   * 那不是"简洁"，那是画面骗人。只在换曲时做一次，之后由用户自己拖。 */
  function fitKeyboardToBars() {
    var p = S.practice;
    if (p.fittedScoreId === p.scoreId) { return false; }
    var ps = (p.bars || []).map(function (b) { return b.pitch; });
    if (!ps.length) { return false; }
    var lo = Math.min.apply(null, ps);
    var hi = Math.max.apply(null, ps);
    var mid = Math.round((lo + hi) / 2);
    p.kbdLow = Math.max(Music.MIDI_MIN,
      Math.min(Music.MIDI_MAX - p.kbdSpan, mid - Math.floor(p.kbdSpan / 2)));
    p.geo = null;
    p.fittedScoreId = p.scoreId;
    return true;
  }

  /* 目标跑出可视范围就把舞台横向拖过去。**只在真的看不见时才动**：
   * 否则用户手动拖到哪儿都会被弹回来。 */
  function followCurrentTarget() {
    var pan = $('kbd');
    if (!pan || !pan.clientWidth) { return false; }
    var geo = stageGeo();
    var lanes = Object.keys(currentTargets()).map(Number)
      .map(function (m) { return geo.lane(m); })
      .filter(function (l) { return !!l; });
    if (!lanes.length) { return false; }
    var lo = Math.min.apply(null, lanes.map(function (l) { return l.x; }));
    var hi = Math.max.apply(null, lanes.map(function (l) { return l.x + l.w; }));
    if (lo >= pan.scrollLeft && hi <= pan.scrollLeft + pan.clientWidth) { return false; }
    pan.scrollLeft = Math.max(0, (lo + hi) / 2 - pan.clientWidth / 2);
    return true;
  }

  /* rAF 只负责画。frameGen 是代际号：切曲/切模式/停止之后，
   * 旧的帧回调即使还在队列里，也会因为代际对不上直接返回，
   * 绝不去改新上下文的任何东西。 */
  function startStageFrames() {
    stopStageFrames();
    var p = S.practice;
    var gen = p.frameGen;
    function frame() {
      if (gen !== S.practice.frameGen) { return; }   // 旧代际的帧：什么都不做
      S.practice.raf = requestAnimationFrame(frame);
      paintStage();
    }
    p.raf = requestAnimationFrame(frame);
    return p.raf;
  }

  function stopStageFrames() {
    var p = S.practice;
    p.frameGen = (p.frameGen || 0) + 1;             // 让所有在飞的旧帧作废
    if (p.raf !== null && p.raf !== undefined) {
      if (typeof cancelAnimationFrame === 'function') { cancelAnimationFrame(p.raf); }
      p.raf = null;
    }
  }

  // ── 常驻顶条 ──
  function renderStageBar() {
    var p = S.practice;
    var sc = practiceScore();
    $('prScore').textContent = sc.title;
    $('prModeNow').textContent = MODE_TITLES[p.mode];
    $('prSpeedNow').textContent = (p.speed * 100) + '%';

    var cur = stageCursor();
    var tick = Stage.tickAtMs(sc, cur.ms, p.speed);
    var seg = Stage.bpmAt(sc, tick);
    // 谱面 BPM 和练习 BPM 是两回事：倍率只改你现在练多快，不改写原谱。
    $('prBpmNow').textContent = '谱面 ' + seg.bpm + ' BPM'
      + (p.speed === 1 ? '' : ' · 现在 ' + (Math.round(seg.bpm * p.speed * 10) / 10) + ' BPM')
      + (seg.segments > 1 ? ' · 第 ' + (seg.segmentTick === 0 ? 1 : '') + '段起点 tick '
        + seg.segmentTick : '');

    // 输入和输出分开显示。没有设备就写未连接；浏览器出声也只是浏览器出声。
    $('prIn').textContent = '输入：未连接 · 屏幕键盘代替 USB-MIDI';
    var out = $('prOut');
    var btnA = $('btnPrAudio');
    if (!Audio.supported) {
      out.className = 'chip chip--warn';
      out.textContent = '输出：这个浏览器没有 Web Audio';
      btnA.hidden = true;
    } else if (!Audio.unlocked) {
      out.className = 'chip chip--muted';
      out.textContent = '输出：浏览器合成音未开启';
      btnA.hidden = false;
    } else {
      out.className = 'chip chip--cyan';
      out.textContent = '输出：浏览器合成音已开启（不是钢琴发声）';
      btnA.hidden = true;
    }
  }

  function renderPracticeEvidence() {
    var p = S.practice;
    var light = $('prLightState');
    var device = $('prDeviceState');
    var input = $('prInputState');
    if (!light || !device || !input) { return; }
    light.textContent = '离线 · 未驱动 · 灯位待实测校准（不使用 MIDI→LED 公式）';
    device.textContent = '未连接真琴；目标推进来自离线引擎/fixture，不是设备确认';
    input.textContent = p.mode === 'pedal'
      ? '屏幕踏板演示输入；CC64/66/67 实机仍待通电验收'
      : '屏幕键盘 / fixture 输入，不代表真琴 NoteOn/NoteOff';
    var pedals = document.querySelectorAll('#prPedals .practice-pedal');
    Array.prototype.forEach.call(pedals, function (item) {
      var cc = item.dataset.pedal;
      var actual = item.querySelector('.practice-pedal__actual');
      if (!actual) { return; }
      if (cc === '64') actual.textContent = '实际 CC64：' + (p.pedal >= 64 ? '踩下（离线演示）' : '抬起（离线演示）');
      if (cc === '66') actual.textContent = '实际 CC66：未连接真琴';
      if (cc === '67') actual.textContent = '实际 CC67：未连接真琴';
    });
  }

  // ── 当前组 / 下一组，紧贴键盘 ──
  function nowPill(cls, text) { return el('span', 'nowrow__pill ' + cls, text); }

  function renderNowRow() {
    var box = $('prNow');
    clear(box);
    var p = S.practice;
    var eng = p.engine;

    if (p.mode === 'wait' && eng && !eng.state.empty) {
      var st = eng.state;
      var g = eng.group();
      box.appendChild(el('span', 'nowrow__label', '当前组'));
      if (g) {
        g.pitches.forEach(function (pitch) {
          var cls = st.satisfied[pitch] ? 'nowrow__pill--done'
            : st.blocked[pitch] ? 'nowrow__pill--wait' : 'nowrow__pill--now';
          box.appendChild(nowPill(cls, Music.name(pitch)
            + (st.blocked[pitch] ? '（先松开）' : '')));
        });
      } else {
        box.appendChild(nowPill('nowrow__pill--done',
          eng.summary().partial ? '局部练完' : '全部完成'));
      }
      var nx = eng.groups[st.cursor + 1];
      box.appendChild(el('span', 'nowrow__label', '下一组'));
      if (nx) {
        nx.pitches.forEach(function (pitch) {
          box.appendChild(nowPill('nowrow__pill--next', Music.name(pitch)));
        });
      } else {
        box.appendChild(el('span', 'nowrow__label', eng.loop ? '（回到开头）' : '（没有了）'));
      }
      return;
    }

    if ((p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && eng && !eng.state.empty) {
      // 同一毫秒上的目标算一组（和弦），下一组是再往后那一刻
      var live = eng.liveTargets();
      box.appendChild(el('span', 'nowrow__label', '当前组'));
      if (!live.length) {
        box.appendChild(el('span', 'nowrow__label', '（没有待命中的目标了）'));
        return;
      }
      var at = live[0].atMs;
      live.filter(function (t) { return t.atMs === at; }).forEach(function (t) {
        box.appendChild(nowPill('nowrow__pill--now', Music.name(t.pitch)));
      });
      box.appendChild(el('span', 'nowrow__label', '@ ' + (at / 1000).toFixed(1) + 's · 下一组'));
      var later = live.filter(function (t) { return t.atMs > at; });
      if (later.length) {
        var at2 = later[0].atMs;
        later.filter(function (t) { return t.atMs === at2; }).forEach(function (t) {
          box.appendChild(nowPill('nowrow__pill--next', Music.name(t.pitch)));
        });
      } else {
        box.appendChild(el('span', 'nowrow__label', eng.loopMs ? '（回到 A 点）' : '（没有了）'));
      }
      return;
    }

    box.appendChild(el('span', 'nowrow__label',
      p.mode === 'demo' ? '演示播放：只放给你看，不判定对错。'
        : p.mode === 'keys' ? '认键：在键盘上找到目标音。'
          : p.mode === 'pedal' ? '踏板课：按四个步骤操作。'
            : '按「开始」载入目标。'));
  }

  // ── 定位（真跳转，不是画面假动） ──
  function renderSeekRow() {
    var box = $('prSeekRow');
    var p = S.practice;
    var eng = p.engine;

    if ((p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && eng && !eng.state.empty) {
      var lo = eng.loopMs ? eng.loopMs.start : 0;
      var hi = eng.loopMs ? eng.loopMs.end : (eng.totalMs || 0);
      var r = $('prSeek');
      if (!r || String(r.min) !== String(lo) || String(r.max) !== String(hi)) {
        clear(box);
        box.appendChild(el('span', 'nowrow__label', '定位'));
        r = document.createElement('input');
        r.type = 'range';
        r.id = 'prSeek';
        r.min = String(lo);
        r.max = String(hi);
        r.step = '50';
        r.setAttribute('aria-label', '定位到时间轴上的某个位置');
        r.addEventListener('input', function () {
          var to = Number(this.value);
          var e2 = seekRuntime(function (eng) {
            if (typeof eng.seekMs === 'function') { eng.seekMs(to); }
          });
          if (!e2) { return; }
          setFeedback(e2.state.message + SEEK_PAUSE_NOTE, 'info');
          renderPractice();
        });
        box.appendChild(r);
        box.appendChild(el('span', 'chip chip--muted', ''));
      }
      // 正在拖的时候不要把值抢回去，否则手一动就被重置
      if (document.activeElement !== r) { r.value = String(Math.round(eng.state.timeMs)); }
      var tag = box.querySelector('.chip');
      if (tag) {
        tag.textContent = (eng.state.timeMs / 1000).toFixed(1) + 's / ' + (hi / 1000).toFixed(1) + 's'
          + (eng.state.seeked ? ' · 已定位过' : '');
      }
      return;
    }

    clear(box);
    if (p.mode === 'wait' && eng && !eng.state.empty) {
      box.appendChild(el('span', 'nowrow__label', '定位'));
      [['-1', '← 上一组'], ['1', '下一组 →']].forEach(function (pair) {
        var b = el('button', 'btn--sm', pair[1]);
        b.type = 'button';
        b.dataset.seekGroup = pair[0];
        b.addEventListener('click', function () {
          var step = Number(pair[0]);
          var e2 = seekRuntime(function (eng) {
            if (typeof eng.seekToGroup === 'function') {
              eng.seekToGroup(eng.state.cursor + step);
            }
          });
          if (!e2) { return; }
          setFeedback(e2.state.message + SEEK_PAUSE_NOTE, 'info');
          renderPractice();
        });
        box.appendChild(b);
      });
      box.appendChild(el('span', 'chip chip--muted',
        '第 ' + (eng.state.cursor + 1) + ' / ' + eng.groups.length + ' 组'
        + (eng.state.seeked ? ' · 已定位过，计数从定位处重新开始' : '')));
      return;
    }
    box.appendChild(el('span', 'nowrow__label', '当前模式没有可定位的时间轴。'));
  }

  // ── AI 调参：只回放 fixture 里写死的模拟提案 ──
  function wideScreen() {
    return !!(window.matchMedia && window.matchMedia('(min-width: 900px)').matches);
  }

  /* 进 AI 区之前**真的**把练习停下来：停 timer、停 rAF、取消已排程的声音，
   * 并把引擎标成用户暂停。不是"看起来停了"。 */
  function pauseForAi() {
    var p = S.practice;
    // 走和定位同一套完整清理：停 timer、停绘制帧、取消已排程的声音，
    // 并**静默松开还按着的键**。
    // 之前这里只有 stopTimer() + Audio.stopAll()，屏幕上按着的键一直留着——
    // 独立复核实测进 AI 区再返回，held 仍然是 1。静默释放不记重按、不推进目标。
    resetPracticeRuntime();
    if (p.engine && p.engine.kind === 'rhythm'
      && p.engine.state.running && !p.engine.state.pausedByUser) {
      p.engine.pauseByUser();
      return true;
    }
    return false;
  }

  function toggleAi() {
    var p = S.practice;
    if (p.aiOpen) { closeAi(); return; }
    p.aiPausedByAi = wideScreen() ? false : pauseForAi();
    p.aiOpen = true;
    renderPractice();
    // 窄屏是"进入一个独立区"，就得真的把人带过去；
    // 停在半屏外只会让人以为按钮没反应。
    if (!wideScreen()) { window.scrollTo(0, 0); }
    setFeedback(p.aiPausedByAi
      ? '已暂停练习并进入 AI 调参区。这里只回放写死的模拟提案，不调用任何模型。返回要点「返回练习」。'
      : 'AI 调参区已打开。这里只回放写死的模拟提案，不调用任何模型。', 'info');
  }

  function closeAi() {
    var p = S.practice;
    var wasPaused = p.aiPausedByAi;
    p.aiOpen = false;
    p.aiPausedByAi = false;
    renderPractice();
    // 明确恢复：返回**不**自动继续走时间轴，要再按一次「继续」。
    setFeedback(wasPaused
      ? '已返回练习。时间轴仍停在原处，按「继续」才会接着走。'
      : '已关闭 AI 调参区。', 'info');
  }

  function renderAiPanel() {
    var p = S.practice;
    var panel = $('prAi');
    var wrap = $('prWrap');
    panel.hidden = !p.aiOpen;
    // 窄屏：AI 区是**独立区**，舞台让位（反正已经真暂停了），不是把面板堆在长长的下面。
    // 宽屏：AI 区是侧栏，舞台照常显示。
    var solo = p.aiOpen && !wideScreen();
    wrap.className = 'stagewrap'
      + (p.aiOpen ? '' : ' stagewrap--solo')
      + (solo ? ' stagewrap--aisolo' : '');
    $('btnPrAi').setAttribute('aria-expanded', String(!!p.aiOpen));
    $('btnPrAi').textContent = p.aiOpen ? 'AI 调参：开' : 'AI 调参';
    if (!p.aiOpen) { return; }

    var body = $('prAiBody');
    clear(body);
    var sc = practiceScore();
    body.appendChild(chip('chip--warn', '模拟提案 · 不调用任何模型 · 不联网'));
    // 舞台被让位时，练习当前是什么状态也得在这里说清楚，不能因为看不见就不说
    if (solo) {
      body.appendChild(el('p', 'note note--first',
        (p.aiPausedByAi ? '练习已暂停' : '练习本来就没在跑')
        + '，舞台先让出位置。点上面的「返回练习」回去；'
        + '回去之后时间轴仍然停着，要再按一次「继续」才走。'));
    }

    var d = sc.edit_demo;
    if (d) {
      var dl = el('dl', 'kv');
      dl.style.marginTop = '10px';
      kvRow(dl, '曲目', sc.title);
      kvRow(dl, '音符', d.note_id);
      kvRow(dl, '字段', d.field);
      kvRow(dl, '建议改为', d.to);
      kvRow(dl, '理由', d.reason);
      kvRow(dl, '不确定性', d.uncertainty);
      body.appendChild(dl);
      var go = el('button', 'btn--sm', '到工作台预览这条提案');
      go.type = 'button';
      go.addEventListener('click', function () {
        openWorkbench(sc.id);
        setFeedback('已打开工作台。提案要在那里预览、确认或撤销，练习页不改谱。', 'info');
      });
      body.appendChild(go);
    } else {
      body.appendChild(el('p', 'note', '这首曲子在 fixture 里没有写演示提案。'));
    }
    body.appendChild(el('p', 'note note--warn',
      '真实 AI 接入不在这一轮：这里没有检索、没有模型调用、没有网络请求。'
      + '改谱一律走工作台的提案 → 预览 → 确认 → 可撤销流程，练习页不直接改谱。'));
  }

  function buildEngine() {
    resetPracticeRuntime();
    S.practice.duetPlayer = 'A';
    S.practice.duetEvents = [];
    var sc = practiceScore();
    var rev = practiceRevision();
    var p = S.practice;
    var lp = (p.loopOn && loopSupported(p.mode)) ? activeLoop() : null;
    p.ctxKey = practiceCtxKey();
    p.handInfo = analyzeHand(rev.notes, p.hand);
    // 音条在这里算一次。倍率只在这一步应用，画面绝不再乘一遍。
    p.bars = Stage.bars({ score: sc, revision: rev, hand: p.hand, speed: p.speed });
    p.engineStampMs = Date.now();
    fitKeyboardToBars();
    resetBarPool();
    if (p.mode === 'wait') {
      var groups = p.handInfo.groups;
      if (lp) {
        groups = groups.filter(function (g) { return g.tick >= lp.startTick && g.tick < lp.endTick; })
          .map(function (g, i) { g.index = i; return g; });
      }
      p.engine = createWaitEngine({ groups: groups, loop: !!lp });
    } else if (p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') {
      var targets = Adapter.rhythmTargets(sc, rev, p.hand, p.speed);
      var totalMs = Math.round(Timing.scaledSeconds(
        Timing.tickToSeconds(sc.tempo_map, sc.ppq, sc.total_ticks), p.speed) * 1000);
      var loopMs = null;
      if (lp) {
        loopMs = {
          start: Math.round(Timing.scaledSeconds(
            Timing.tickToSeconds(sc.tempo_map, sc.ppq, lp.startTick), p.speed) * 1000),
          end: Math.round(Timing.scaledSeconds(
            Timing.tickToSeconds(sc.tempo_map, sc.ppq, lp.endTick), p.speed) * 1000)
        };
      }
      p.engine = createRhythmEngine({
        targets: targets,
        totalMs: totalMs,
        loopMs: loopMs,
        windowMs: S.contract.practice_defaults.rhythm_window_ms,
        algorithm: S.contract.practice_defaults.rhythm_algorithm
      });
    } else if (p.mode === 'keys') {
      p.engine = null;
      newKeysQuiz();
    } else if (p.mode === 'pedal') {
      p.engine = null;
      p.pedalStep = 0;
    } else {
      p.engine = null;
      p.demoStart = 0;
    }
  }

  function newKeysQuiz() {
    var rev = practiceRevision();
    var pool = rev.notes.map(function (n) { return n.pitch; });
    var pick = pool[Math.floor(Math.random() * pool.length)];
    S.practice.keysQuiz = { target: pick, answered: false, wrong: 0 };
  }

  var MODE_TITLES = {
    wait: '等待模式', rhythm: '节奏模式', keys: '认键', pedal: '踏板',
    duet: '双人合奏', sight_reading: '视奏模式', demo: '演示播放'
  };

  function renderModePanel() {
    var p = S.practice;
    $('prPanelTitle').textContent = MODE_TITLES[p.mode];
    var panel = $('prPanel');
    clear(panel);

    if (p.mode === 'wait') {
      $('prPanelHint').textContent = '按齐才前进 · 错音不放行';
      if (!p.engine) { panel.appendChild(el('p', 'note note--first', '按「开始」载入目标组。')); return; }
      if (p.engine.state.empty) { renderEmptyTargets(panel); return; }
      var st = p.engine.state;
      var g = p.engine.group();
      panel.appendChild(el('p', 'note note--first',
        '目标组 ' + Math.min(st.cursor + 1, p.engine.groups.length) + ' / ' + p.engine.groups.length
        + (g && g.isChord ? '（这是一个和弦：三个键一起按，不是"一个调"）' : '')));
      if (g) {
        var t = el('div', 'target');
        g.pitches.forEach(function (pitch) {
          var cls = 'target__pill';
          if (st.satisfied[pitch]) { cls += ' target__pill--done'; }
          else if (st.blocked[pitch]) { cls += ' target__pill--wait'; }
          var pill = el('span', cls, Music.name(pitch) + ' · ' + pitch);
          if (st.blocked[pitch]) { pill.textContent += '（先松开）'; }
          t.appendChild(pill);
        });
        panel.appendChild(t);
      } else {
        var sw = p.engine.summary();
        panel.appendChild(el('div', 'feedback feedback--ok',
          sw.partial
            ? '从定位处开始的这一段练完了 —— 这不是完整一遍。'
            : '全部目标组完成。'));
      }
      var s = p.engine.summary();
      if (s.partial) { panel.appendChild(partialBanner(s)); }
      panel.appendChild(el('p', 'note', s.note));
      panel.appendChild(el('p', 'note note--warn', s.chordWindowNote));
      if (s.looping) {
        panel.appendChild(el('p', 'note', '循环开启：跑到 B 点会真的回到 A 点，'
          + '当前是第 ' + (s.laps + 1) + ' 遍。回绕后按住不放的目标同样要先松开。'));
      }
    } else if (p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') {
      $('prPanelHint').textContent = p.mode === 'duet'
        ? '一台钢琴本地双人 · 当前演奏者可切换 · 个人与合作分开统计'
        : p.mode === 'sight_reading' ? '减少提示 · 时间轴仍按真实目标推进' : '时间不停 · 错音只反馈';
      if (!p.engine) { panel.appendChild(el('p', 'note note--first', '按「开始」启动模拟时钟。')); return; }
      if (p.engine.state.empty) { renderEmptyTargets(panel); return; }
      var rst = p.engine.state;
      panel.appendChild(el('p', 'note note--first',
        '模拟时钟 ' + (rst.timeMs / 1000).toFixed(1) + 's / ' + (p.engine.totalMs / 1000).toFixed(1) + 's'
        + (rst.pausedByUser ? '（你已暂停）' : rst.running ? '（走着）' : '（未开始）')));
      var tl = el('div', 'timeline');
      var fill = el('div', 'timeline__fill');
      fill.style.width = Math.min(100, p.engine.totalMs ? (rst.timeMs / p.engine.totalMs * 100) : 0) + '%';
      tl.appendChild(fill);
      panel.appendChild(tl);
      // 必须走引擎的 liveTargets()：自己写 filter 就会像上一版那样漏掉 skipped，
      // 定位到 1.5s 之后还在指着一个用户根本弹不到的 C4@0.0s。
      var next = p.engine.liveTargets()[0];
      panel.appendChild(el('p', 'note', next
        ? ('下一个目标：' + Music.name(next.pitch) + ' 在 ' + (next.atMs / 1000).toFixed(1) + 's')
        : (rst.skipped ? '这一段里没有待命中的目标了（有 ' + rst.skipped + ' 个在定位时被跳过）。'
          : '没有待命中的目标了。')));
      var sm = p.engine.summary();
      if (sm.partial) { panel.appendChild(partialBanner(sm)); }
      if (p.mode === 'duet') {
        var playerBox = el('div', 'duet-player');
        playerBox.appendChild(el('p', 'note note--first', '同一台钢琴 · 两人轮流或按分工演奏；当前输入归属：玩家 ' + p.duetPlayer));
        ['A', 'B'].forEach(function (player) {
          var pick = el('button', 'btn--sm' + (p.duetPlayer === player ? ' btn--primary' : ''), '切到玩家 ' + player);
          pick.type = 'button';
          pick.setAttribute('aria-pressed', String(p.duetPlayer === player));
          pick.addEventListener('click', function () {
            p.duetPlayer = player;
            setFeedback('已切到玩家 ' + player + '；接下来按键计入玩家 ' + player + '。', 'info');
            renderPractice();
          });
          playerBox.appendChild(pick);
        });
        playerBox.appendChild(el('p', 'note', '本地双人不需要联网；同一把琴的输入通过当前玩家切换归属。'));
        panel.appendChild(playerBox);
      }
      panel.appendChild(el('p', 'note note--warn',
        (p.mode === 'duet' ? '双人评分会分开保存 A/B 个人表现，并另算共同目标与合作完成度。' : '')
        + (p.mode === 'sight_reading' ? '视奏模式：隐藏部分目标提示，仍不把演示墙钟当作用户输入。' : '')
        + sm.label + ' · 算法 ' + sm.algorithm + ' · 匹配窗口 ±' + sm.windowMs + 'ms · ' + sm.note));
    } else if (p.mode === 'keys') {
      $('prPanelHint').textContent = '找到这个音';
      if (!p.keysQuiz) { newKeysQuiz(); }
      var q = p.keysQuiz;
      panel.appendChild(el('p', 'note note--first', '在下面的键盘上找到：'));
      var tq = el('div', 'target');
      tq.appendChild(el('span', 'target__pill', Music.nameBoth(q.target) + ' · MIDI ' + q.target));
      panel.appendChild(tq);
      panel.appendChild(el('p', 'note',
        '科学音高记法：C4 = MIDI 60。有些设备把它显示成 C3，那只是音名显示设置，不改 MIDI 号。'
        + '黑键给出两个同音异名写法，没有调性语境时不替你选一个。'));
      var again = el('button', 'btn--sm', '换一题');
      again.type = 'button';
      again.addEventListener('click', function () { newKeysQuiz(); renderPractice(); });
      panel.appendChild(again);
    } else if (p.mode === 'pedal') {
      $('prPanelHint').textContent = '弹下 → 踩下 → 松键 → 抬踏板';
      var lesson = (S.contract.lessons || []).filter(function (l) { return l.id === 'l-pedal'; })[0];
      var stepsArr = lesson ? lesson.task.steps : [];
      var ol = el('ol', 'steps');
      stepsArr.forEach(function (txt, i) {
        var li = document.createElement('li');
        li.appendChild(el('strong', null, txt));
        li.appendChild(el('div', 'note', i < p.pedalStep ? '已完成' : (i === p.pedalStep ? '← 现在做这一步' : '等待')));
        ol.appendChild(li);
      });
      panel.appendChild(ol);
      panel.appendChild(el('p', 'note note--warn',
        lesson ? lesson.task.hint : '踏板不能代替手指按住或重新触发目标音。'));
    } else {
      $('prPanelHint').textContent = '只演示，不判定你的对错';
      panel.appendChild(el('p', 'note note--first',
        '演示播放会沿着 piano roll 走一遍并点亮键盘。它不评价你弹得对不对。'));
      if (!Audio.supported) {
        panel.appendChild(chip('chip--warn', '这个浏览器没有 Web Audio，只有画面没有声音'));
      } else if (!Audio.unlocked) {
        var u = el('button', 'btn--sm', '开启浏览器声音');
        u.type = 'button';
        u.addEventListener('click', function () { Audio.unlock(); renderPractice(); });
        panel.appendChild(u);
        panel.appendChild(el('p', 'note', '浏览器要求先有一次真实点击才允许出声。'));
      } else {
        panel.appendChild(chip('chip--cyan', '声音已开启：这是浏览器合成音，不是钢琴发声'));
      }
    }
  }

  /* 局部练习横幅。summary().seekNote 之前算出来了却没有任何界面消费它——
   * 于是定位之后，统计上看不出这是局部成绩，等待模式跳到尾组还敢说"全部完成"。
   * 现在统计、模式面板、结束提示三处都挂着它；循环回绕**不清**这个标记，
   * 只有真正重新开始（reset / 重建引擎）才清。 */
  function partialBanner(sm) {
    var box = el('div', 'partial');
    box.appendChild(el('strong', null, sm.partialLabel + '（不是完整一遍）'));
    box.appendChild(el('div', null, sm.seekNote));
    return box;
  }

  /* 没有目标 ≠ 练完了。这里必须说清是"这一手没有音符"还是"整首都没标左右手"，
   * 并且不显示完成、不显示成绩、不让开始。 */
  function renderEmptyTargets(panel) {
    var info = S.practice.handInfo || { reason: '这一手没有目标音。', unknown: 0, total: 0 };
    var box = el('div', 'empty');
    box.appendChild(el('strong', null, '这一手没有目标音'));
    box.appendChild(el('div', null, info.reason));
    panel.appendChild(box);
    var dl = el('dl', 'kv');
    dl.style.marginTop = '10px';
    kvRow(dl, '当前手别', handLabel(S.practice.hand));
    kvRow(dl, '音符总数', info.total);
    kvRow(dl, '未标注手别', info.unknown + ' 个（hand=unknown）');
    panel.appendChild(dl);
    panel.appendChild(el('p', 'note note--warn',
      '未标注的音符没有被算进任何一只手，也没有被悄悄丢掉——它们就是上面这个数字。'
      + '后端 midi-preview-v1 导入的曲子 hand 恒为 unknown，要人工标注之后才能分手练。'));
    panel.appendChild(el('p', 'note', '这不是"练习完成"，所以不显示进度、不给成绩。'));
  }

  function renderStats() {
    var box = $('prStats');
    clear(box);
    var p = S.practice;
    function stat(k, v) {
      var s = el('div', 'stat');
      s.appendChild(el('span', 'stat__k', k));
      s.appendChild(el('span', 'stat__v', v));
      box.appendChild(s);
    }
    if ((p.mode === 'wait' || p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && p.engine && p.engine.state.empty) {
      stat('目标数', 0);
      stat('状态', '无目标');
      return;                       // 不给完成度、不给成绩
    }
    if (p.mode === 'wait' && p.engine) {
      var s = p.engine.summary();
      stat('已完成组', s.groupsDone + ' / ' + s.groupsTotal);
      stat('错音次数', s.wrongNotes);
      stat('重按次数', s.retries);
      if (s.looping) { stat('循环遍数', s.laps + 1); }
      // 局部成绩必须在统计里就看得出来，不能只藏在一句说明里
      if (s.partial) { stat('本轮范围', s.partialLabel); }
    } else if ((p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && p.engine) {
      var r = p.engine.summary();
      stat('命中', r.matched);
      stat('漏音', r.missed);
      stat('多弹', r.extra);
      stat('跳过', r.skipped);
      stat('目标数', r.targets);
      if (r.looping) { stat('循环遍数', r.laps + 1); }
      if (r.partial) { stat('本轮范围', r.partialLabel); }
      if (p.mode === 'duet') {
        var duet = scoreDuet({targets: p.engine.targets, events: p.duetEvents, evidence: 'simulated'});
        stat('玩家 A', duet.players.A.total == null ? '未评分' : duet.players.A.total + ' 分');
        stat('玩家 B', duet.players.B.total == null ? '未评分' : duet.players.B.total + ' 分');
        stat('合作完成度', duet.cooperation == null ? '未评分' : duet.cooperation + ' 分');
        stat('证据', '屏幕模拟 · 非真琴输入');
      }
    } else if (p.mode === 'keys' && p.keysQuiz) {
      stat('本题错次', p.keysQuiz.wrong);
      stat('状态', p.keysQuiz.answered ? '已答对' : '进行中');
    } else if (p.mode === 'pedal') {
      stat('步骤', p.pedalStep + ' / 4');
      stat('CC64', p.pedal);
    }
  }

  function setFeedback(text, kind) {
    var f = $('prFeedback');
    f.className = 'feedback feedback--' + (kind || 'info');
    f.textContent = text;
  }

  // ── 88 键缩略带 ──
  function renderMini() {
    var box = $('miniKeys');
    clear(box);
    var keys = Music.keys();
    var whites = keys.filter(function (k) { return !k.black; });
    var w = 100 / whites.length;
    var down = downPitches();
    var targets = currentTargets();
    keys.forEach(function (k) {
      if (k.black) { return; }
      var d = el('div', 'mini__w' + (down[k.midi] ? ' mini__w--on' : targets[k.midi] ? ' mini__w--target' : ''));
      d.style.left = (k.whiteIndex * w) + '%';
      d.style.width = w + '%';
      box.appendChild(d);
    });
    keys.forEach(function (k) {
      if (!k.black) { return; }
      var b = el('div', 'mini__b' + (down[k.midi] ? ' mini__b--on' : targets[k.midi] ? ' mini__b--target' : ''));
      b.style.left = ((k.whiteIndex + 1) * w - w * 0.3) + '%';
      b.style.width = (w * 0.6) + '%';
      box.appendChild(b);
    });
    var view = el('div', 'mini__view');
    var loK = Music.keys().filter(function (k) { return k.midi >= S.practice.kbdLow; })[0];
    var hiMidi = S.practice.kbdLow + S.practice.kbdSpan;
    var hiK = Music.keys().filter(function (k) { return k.midi <= hiMidi; }).slice(-1)[0];
    view.style.left = (loK.whiteIndex * w) + '%';
    view.style.width = Math.max(2, (hiK.whiteIndex - loK.whiteIndex + 1) * w) + '%';
    box.appendChild(view);

    $('miniInfo').textContent = '88 键：MIDI ' + Music.MIDI_MIN + '–' + Music.MIDI_MAX
      + '（A0–C8），' + Music.whiteCount() + ' 白 + ' + (88 - Music.whiteCount()) + ' 黑。'
      + '白框是下面局部键盘的可见范围。缩略带只做概览，不要求每个键都能点。';
  }

  function downPitches() {
    var p = S.practice;
    var out = {};
    if (p.engine && p.engine.state.held) {
      Object.keys(p.engine.state.held).forEach(function (k) { out[k] = true; });
    }
    Object.keys(uiHeld).forEach(function (k) { out[k] = true; });
    return out;
  }

  function currentTargets() {
    var p = S.practice;
    var out = {};
    if (p.mode === 'wait' && p.engine) {
      var g = p.engine.group();
      if (g) { g.pitches.forEach(function (x) { out[x] = true; }); }
    } else if (p.mode === 'rhythm' && p.engine) {
      // 键盘高亮同样走 liveTargets()，否则琴键会亮在一个已跳过的音上
      var next = p.engine.liveTargets()[0];
      if (next) { out[next.pitch] = true; }
    } else if (p.mode === 'keys' && p.keysQuiz) {
      out[p.keysQuiz.target] = true;
    }
    return out;
  }

  // ── 局部可弹键盘 ──
  var uiHeld = {};
  var lastWrong = null;

  function renderKeyboard() {
    var inner = $('kbdInner');
    clear(inner);
    var p = S.practice;
    // 琴键和音条共用 Stage.geometry：它们不是"两套坐标凑得差不多"，是同一套。
    var geo = stageGeo();
    var lo = geo.lowMidi;
    var hi = geo.highMidi;
    inner.style.width = geo.width + 'px';
    var targets = currentTargets();

    Music.keys().filter(function (k) { return k.midi >= lo && k.midi <= hi; }).forEach(function (k) {
      var lane = geo.lane(k.midi);
      var b = el('button', 'key ' + (k.black ? 'key--b' : 'key--w'));
      b.type = 'button';
      b.dataset.midi = String(k.midi);
      b.textContent = k.black ? '' : k.name;
      b.setAttribute('aria-label', k.nameBoth + ' MIDI ' + k.midi);
      b.style.left = lane.x + 'px';
      b.style.width = lane.w + 'px';
      if (targets[k.midi]) { b.classList.add('key--target'); }
      if (uiHeld[k.midi]) { b.classList.add('key--down'); }
      if (lastWrong === k.midi) { b.classList.add('key--wrong'); }
      if (p.mode === 'wait' && p.engine && p.engine.state.satisfied[k.midi]) { b.classList.add('key--done'); }

      b.addEventListener('pointerdown', function (ev) {
        ev.preventDefault();
        keyDown(k.midi);
      });
      b.addEventListener('pointerup', function () { keyUp(k.midi); });
      b.addEventListener('pointerleave', function () { if (uiHeld[k.midi]) { keyUp(k.midi); } });
      b.addEventListener('pointercancel', function () { if (uiHeld[k.midi]) { keyUp(k.midi); } });
      inner.appendChild(b);
    });

    $('kbdRange').textContent = '可见 ' + Music.name(lo) + '（' + lo + '）– ' + Music.name(hi) + '（' + hi + '）';
  }

  function keyDown(midi) {
    if (uiHeld[midi]) { return; }
    uiHeld[midi] = true;
    lastWrong = null;
    var p = S.practice;

    // 踏板课刻意不发声：这里没有实现 CC64 延音，一个 0.35 秒的短音
    // 反而会让"松键后声音还在"的说法变成假的。
    if (Audio.unlocked && p.mode !== 'pedal') { Audio.tone(midi, 0.35); }

    if (p.mode === 'wait' && p.engine) {
      var st = p.engine.noteOn(midi);
      if (st.lastEvent === 'wrong') { lastWrong = midi; }
      setFeedback(st.message, st.lastEvent === 'wrong' ? 'warn'
        : st.lastEvent === 'need-release' ? 'warn'
          : st.lastEvent === 'finished' ? 'ok' : 'info');
    } else if ((p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && p.engine) {
      var rst = p.engine.noteOn(midi);
      if (rst.lastEvent === 'extra') { lastWrong = midi; }
      if (p.mode === 'duet') {
        p.duetEvents.push(practiceEvent('note_on', {pitch: midi, timeMs: rst.timeMs,
          player: p.duetPlayer, source: 'screen'}));
      }
      setFeedback((p.mode === 'duet' ? '玩家 ' + p.duetPlayer + '：' : '')
        + rst.message + '（时间轴没有因此停下）', rst.lastEvent === 'extra' ? 'warn' : 'info');
    } else if (p.mode === 'keys' && p.keysQuiz) {
      if (midi === p.keysQuiz.target) {
        p.keysQuiz.answered = true;
        setFeedback('对了：' + Music.nameBoth(midi) + ' = MIDI ' + midi + '。', 'ok');
      } else {
        p.keysQuiz.wrong += 1;
        lastWrong = midi;
        var diff = midi - p.keysQuiz.target;
        setFeedback('不是这个。你按的是 ' + Music.name(midi) + '（' + midi + '），目标是 '
          + Music.name(p.keysQuiz.target) + '（' + p.keysQuiz.target + '），差 '
          + Math.abs(diff) + ' 个半音，' + (diff > 0 ? '偏高' : '偏低') + '。', 'warn');
      }
      // 认键模式滚动到按下的音
      scrollKeyIntoView(midi);
    } else if (p.mode === 'pedal') {
      if (p.pedalStep === 0 && midi === 60) {
        p.pedalStep = 1;
        setFeedback('第 1 步完成：C4 已按下。接着踩踏板。', 'ok');
      } else if (p.pedalStep === 2) {
        setFeedback('这一步要松开 C4，不是再按别的键。', 'warn');
      } else if (p.pedalStep === 0) {
        setFeedback('这一课从按下 C4 开始。', 'warn');
      }
    }
    renderPractice();
  }

  function keyUp(midi) {
    if (!uiHeld[midi]) { return; }
    delete uiHeld[midi];
    var p = S.practice;
    if (p.mode === 'wait' && p.engine) {
      var st = p.engine.noteOff(midi);
      if (st.message) { setFeedback(st.message, 'info'); }
    } else if (p.mode === 'duet' && p.engine) {
      p.duetEvents.push(practiceEvent('note_off', {pitch: midi, timeMs: p.engine.state.timeMs,
        player: p.duetPlayer, source: 'screen'}));
    } else if (p.mode === 'pedal') {
      if (p.pedalStep === 2 && midi === 60) {
        p.pedalStep = 3;
        setFeedback('第 3 步完成：手已经离开 C4，踏板还踩着。'
          + '真钢琴上这时声音会继续；本原型没有合成踏板延音，所以你不会听到任何声音——'
          + '这一课只演示操作步骤。要点是：即使声音在延续，谱面要求重新按 C4 时踏板也不算数。', 'ok');
      }
    }
    renderPractice();
  }

  // 局部键盘的可见范围只在这里改，改完瀑布流跟着一起动（它们共用 geo）
  function setKbdLow(v) {
    var p = S.practice;
    p.kbdLow = Math.max(Music.MIDI_MIN, Math.min(Music.MIDI_MAX - p.kbdSpan, v));
    renderKeyboard();
    renderMini();
    paintStage();
  }

  function scrollKeyIntoView(midi) {
    var kbd = $('kbd');
    var btn = kbd.querySelector('button[data-midi="' + midi + '"]');
    if (!btn) { return; }
    var target = btn.offsetLeft - kbd.clientWidth / 2 + btn.offsetWidth / 2;
    kbd.scrollLeft = Math.max(0, target);
  }

  function togglePedal() {
    var p = S.practice;
    p.pedal = p.pedal >= 64 ? 0 : 127;
    var btn = $('btnPedal');
    btn.textContent = '踏板 CC64：' + (p.pedal >= 64 ? '踩下' : '抬起');
    btn.setAttribute('aria-pressed', String(p.pedal >= 64));
    $('pedalInfo').textContent = 'CC64 = ' + p.pedal;

    if (p.mode === 'wait' && p.engine) {
      var st = p.engine.pedal(p.pedal);
      setFeedback(st.message + ' 目标组不会因为踩踏板而通过。', 'warn');
    } else if ((p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && p.engine) {
      setFeedback(p.engine.pedal(p.pedal).message, 'info');
    } else if (p.mode === 'pedal') {
      if (p.pedalStep === 1 && p.pedal >= 64) {
        p.pedalStep = 2;
        setFeedback('第 2 步完成：踏板踩下。现在松开 C4，听听声音还在不在。', 'ok');
      } else if (p.pedalStep === 3 && p.pedal < 64) {
        p.pedalStep = 4;
        setFeedback('第 4 步完成：抬起踏板。真钢琴上到这一步声音才真正停；'
          + '本原型没有合成延音，全程都没有声音。'
          + '整课结论：踏板保持的是声音，不是手指——目标音仍然必须手指重新按下。', 'ok');
      } else if (p.pedalStep === 0) {
        setFeedback('先按下 C4，再踩踏板。', 'warn');
      }
    } else {
      setFeedback('踏板 CC64 = ' + p.pedal + '。它只改踏板状态，不产生任何 NoteOn。', 'info');
    }
    renderPractice();
  }

  function startPractice() {
    var p = S.practice;
    ensureEngine();
    if (p.engine && p.engine.state && p.engine.state.empty) {
      setFeedback('这一手没有目标音，无法开始。换一只手，或先给音符标注左右手。', 'warn');
      renderPractice();
      return;
    }
    resetPracticeRuntime();
    if (p.mode === 'wait') {
      if (!p.engine) { buildEngine(); }
      p.engine.reset();
      p.engineStampMs = Date.now();
      setFeedback('等待模式：按齐这一组的目标音才会前进。弹错只提示，不会前进，也不会清掉已按对的音。'
        + '瀑布流停在当前目标上——没按齐，画面一帧都不会往前。', 'info');
      $('btnPrPause').disabled = true;
    } else if (p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') {
      if (!p.engine) { buildEngine(); }
      p.engine.reset();
      p.engine.start();
      $('btnPrPause').disabled = false;
      startRhythmTimer();
      setFeedback(p.mode === 'duet'
        ? '双人合奏：当前是本地双角色评分骨架；个人输入和合作完成度分开记录。'
        : p.mode === 'sight_reading'
          ? '视奏模式：时间轴开始走，提示减少；当前仍使用屏幕键盘，不代表真琴输入。'
          : '节奏模式：时间轴开始走。弹错只反馈、不暂停。只有你按暂停才会停。', 'info');
    } else if (p.mode === 'keys') {
      newKeysQuiz();
      setFeedback('在键盘上找到目标音。按下后会自动滚到你按的那个键。', 'info');
      $('btnPrPause').disabled = true;
    } else if (p.mode === 'pedal') {
      p.pedalStep = 0;
      p.pedal = 0;
      $('btnPedal').textContent = '踏板 CC64：抬起';
      $('pedalInfo').textContent = 'CC64 = 0';
      setFeedback('第 1 步：先按下 C4。', 'info');
      $('btnPrPause').disabled = true;
    } else {
      runDemo();
      $('btnPrPause').disabled = false;
    }
    renderPractice();
  }

  function runDemo() {
    var p = S.practice;
    var sc = practiceScore();
    var rev = practiceRevision();
    var notes = (p.hand === 'both') ? rev.notes : rev.notes.filter(function (n) { return n.hand === p.hand; });
    var seq = notes.map(function (n) {
      return {
        pitch: n.pitch,
        at: Timing.scaledSeconds(Timing.tickToSeconds(sc.tempo_map, sc.ppq, n.start_tick), p.speed),
        // 时长必须是 T(start+dur)-T(start)，不能是 T(dur)：见 Timing.spanSeconds 的注释
        dur: Timing.spanSeconds(sc.tempo_map, sc.ppq, n.start_tick, n.duration_tick, p.speed)
      };
    });
    if (Audio.unlocked) { Audio.sequence(seq); }
    var t0 = Date.now();
    var totalMs = Math.round(Timing.scaledSeconds(
      Timing.tickToSeconds(sc.tempo_map, sc.ppq, sc.total_ticks), p.speed) * 1000);
    // 演示播放有自己的播放墙钟。Stage.cursorMs 会把来源标成 demo-wall-clock，
    // 不冒充练习引擎，也不参与任何判定。
    p.demoT0 = t0;
    p.demoTotalMs = totalMs;
    p.demoRunning = true;
    setFeedback('演示播放中' + (Audio.unlocked ? '（带浏览器合成音）' : '（没有声音，只有画面）')
      + '。这是演示，不判定你的对错。', 'info');
    var demoGen = RT.generation();         // 演示播放的回调同样要认代际
    var demoEng = p.engine;
    p.timer = setInterval(function () {
      if (!RT.accepts(demoGen, demoEng)) { return; }
      var now = (Date.now() - t0);
      uiHeld = {};
      seq.forEach(function (n) {
        if (now >= n.at * 1000 && now < (n.at + n.dur) * 1000) { uiHeld[n.pitch] = true; }
      });
      if (now > totalMs + 300) {
        p.demoElapsedMs = totalMs;
        stopTimer();
        uiHeld = {};
        setFeedback('演示播放结束。', 'ok');
      }
      renderPractice();
    }, 80);
    startStageFrames();
  }

  // ═════════════ 教学 ═════════════

  function renderLessons() {
    var list = $('lessonList');
    clear(list);
    (S.contract.lessons || []).forEach(function (l) {
      var item = el('div', 'item');
      var top = el('div', 'item__top');
      top.appendChild(el('span', 'item__title', l.title));
      top.appendChild(chip('chip--cyan', l.group));
      item.appendChild(top);
      item.appendChild(el('p', 'note', l.goal));
      var b = el('button', 'btn--sm btn--primary', '开始这一课');
      b.type = 'button';
      b.addEventListener('click', function () { startLesson(l); });
      item.appendChild(b);
      list.appendChild(item);
    });
    renderLessonPanel();
  }

  function startLesson(l) {
    S.lesson = { id: l.id, done: false, wrong: 0, pressed: {} };
    var t = l.task;
    if (t.type === 'find-key' || t.type === 'chord') {
      S.practice.scoreId = S.practice.scoreId || S.contract.scores[0].id;
    }
    if (t.type === 'hand-select') {
      S.practice.scoreId = t.score_id;
      S.practice.hand = t.hand;
      S.practice.mode = 'wait';
      buildEngine();
      openPractice();
      setFeedback('已切到「只练 ' + t.hand + '」。左右手是人工标注的，不是从轨道号推的。', 'info');
      return;
    }
    if (t.type === 'inspect') {
      openWorkbench(t.score_id);
      return;
    }
    if (t.type === 'pedal-sequence') {
      S.practice.mode = 'pedal';
      buildEngine();
      openPractice();
      startPractice();
      return;
    }
    renderLessonPanel();
  }

  function renderLessonPanel() {
    var box = $('lessonPanel');
    clear(box);
    if (!S.lesson) { return; }
    var l = (S.contract.lessons || []).filter(function (x) { return x.id === S.lesson.id; })[0];
    if (!l) { return; }
    var t = l.task;
    if (t.type !== 'find-key' && t.type !== 'chord') { return; }

    var card = el('div', 'card');
    var head = el('div', 'card__head');
    head.appendChild(el('h3', 'card__title', l.title));
    head.appendChild(chip('chip--amber', '模拟输入'));
    card.appendChild(head);
    card.appendChild(el('p', 'note note--first', t.hint));

    var tgt = el('div', 'target');
    t.targets.forEach(function (p) {
      var done = S.lesson.pressed[p];
      tgt.appendChild(el('span', 'target__pill' + (done ? ' target__pill--done' : ''),
        Music.nameBoth(p) + ' · ' + p));
    });
    card.appendChild(tgt);

    var pad = el('div', 'row row--tight');
    pad.style.marginTop = '12px';
    // 目标音 + 两个干扰音，全部真实改状态
    var choices = t.targets.slice();
    [t.targets[0] - 1, t.targets[0] + 2].forEach(function (x) {
      if (Music.inRange(x) && choices.indexOf(x) < 0) { choices.push(x); }
    });
    choices.sort(function (a, b) { return a - b; });
    choices.forEach(function (p) {
      var b = el('button', 'btn--sm', Music.name(p) + ' (' + p + ')');
      b.type = 'button';
      b.addEventListener('click', function () {
        if (t.targets.indexOf(p) >= 0) {
          S.lesson.pressed[p] = true;
          var all = t.targets.every(function (x) { return S.lesson.pressed[x]; });
          S.lesson.done = all;
        } else {
          S.lesson.wrong += 1;
        }
        renderLessonPanel();
      });
      pad.appendChild(b);
    });
    card.appendChild(pad);

    var msg = el('div', 'feedback ' + (S.lesson.done ? 'feedback--ok' : S.lesson.wrong ? 'feedback--warn' : 'feedback--info'));
    if (S.lesson.done) {
      msg.textContent = t.type === 'chord'
        ? '按齐了。这三个音同时发声叫和弦（C 大三和弦），不是「一个调」。'
        : '找对了。';
    } else if (S.lesson.wrong) {
      msg.textContent = '错了 ' + S.lesson.wrong + ' 次，目标还没按齐。已按对的不会被清掉。';
    } else {
      msg.textContent = '点下面的音名按钮，把目标按齐。';
    }
    card.appendChild(msg);

    var reset = el('button', 'btn--sm', '重来');
    reset.type = 'button';
    reset.style.marginTop = '10px';
    reset.addEventListener('click', function () {
      S.lesson.pressed = {};
      S.lesson.wrong = 0;
      S.lesson.done = false;
      renderLessonPanel();
    });
    card.appendChild(reset);
    box.appendChild(card);
  }

  // ═════════════ 设备与设置（二级） ═════════════

  function runOfflineDemoChecks() {
    var checks = [];
    function check(label, fn) {
      try { fn(); checks.push({label: label, ok: true}); }
      catch (error) { checks.push({label: label, ok: false, reason: error.message}); }
    }
    check('88 键范围 A0–C8', function () {
      var keys = Music.keys();
      if (keys.length !== 88 || keys[0].midi !== 21 || keys[87].midi !== 108) throw new Error('键盘范围不正确');
    });
    check('等待模式按对才推进', function () {
      var e = createWaitEngine({groups: [{pitches: [60], tick: 0}]});
      if (e.noteOn(61).lastEvent !== 'wrong' || e.noteOn(60).lastEvent !== 'finished') throw new Error('目标推进不符合等待规则');
    });
    check('节奏模式暂停真的停时钟', function () {
      var e = createRhythmEngine({targets: [{id: 'c', pitch: 60, atMs: 0}], totalMs: 1000});
      e.start(); e['pause' + 'ByUser'](); var before = e.state.timeMs; e.advance(500);
      if (e.state.timeMs !== before) throw new Error('暂停后时间轴仍在走');
    });
    check('键盘几何覆盖 88 键', function () {
      var geo = Stage.geometry({lowMidi: 21, highMidi: 108});
      if (geo.lowMidi !== 21 || geo.highMidi !== 108 || geo.width <= 0) throw new Error('几何范围不完整');
    });
    check('同琴双人保留 A/B 个人结果', function () {
      var r = scoreDuet({targets: [{id: 'a', pitch: 60, atMs: 0, player: 'A'}, {id: 'b', pitch: 64, atMs: 0, player: 'B'}], events: [
        practiceEvent('note_on', {pitch: 60, timeMs: 0, player: 'A'}),
        practiceEvent('note_on', {pitch: 64, timeMs: 0, player: 'B'})]});
      if (r.players.A.totals.matched !== 1 || r.players.B.totals.matched !== 1) throw new Error('A/B 归属丢失');
    });
    return checks;
  }

  function renderOfflineDemoTest() {
    var root = $('maintDemoTest');
    clear(root);
    var checks = runOfflineDemoChecks();
    var passed = checks.filter(function (item) { return item.ok; }).length;
    var head = el('div', 'debug-test__head');
    head.appendChild(el('strong', null, '基础 Demo 离线自测'));
    head.appendChild(chip(passed === checks.length ? 'chip--ok' : 'chip--warn', passed + ' / ' + checks.length + ' PASS'));
    root.appendChild(head);
    root.appendChild(el('p', 'note', '仅验证离线逻辑与界面契约，不连接真琴、不发送灯光命令。'));
    var list = el('div', 'debug-test__list');
    checks.forEach(function (item) {
      var row = el('div', 'debug-test__row');
      row.appendChild(el('span', null, item.label));
      row.appendChild(el('span', item.ok ? 'chip--ok' : 'chip--warn', item.ok ? 'PASS' : 'FAIL · ' + item.reason));
      list.appendChild(row);
    });
    root.appendChild(list);
  }

  function runOfflinePracticeChecks() {
    var checks = [];
    function check(label, fn) {
      try { fn(); checks.push({label: label, ok: true}); }
      catch (error) { checks.push({label: label, ok: false, reason: error.message}); }
    }
    check('等待模式错音不放行', function () {
      var e = createWaitEngine({groups: [{pitches: [60, 64], tick: 0}]});
      if (e.noteOn(60).lastEvent === 'finished' || e.noteOn(61).lastEvent !== 'wrong') throw new Error('错音放行或状态错误');
    });
    check('等待模式和弦必须按齐', function () {
      var e = createWaitEngine({groups: [{pitches: [60, 64], tick: 0}]});
      e.noteOn(60); if (e.state.completed !== 0) throw new Error('单个音提前完成和弦');
      if (e.noteOn(64).lastEvent !== 'finished') throw new Error('和弦按齐未完成');
    });
    check('重复音必须释放再重按', function () {
      var e = createWaitEngine({groups: [{pitches: [60], tick: 0}, {pitches: [60], tick: 480}]});
      e.noteOn(60); if (e.noteOn(60).lastEvent !== 'need-release') throw new Error('重复音未要求释放');
      e.noteOff(60); if (e.noteOn(60).lastEvent !== 'finished') throw new Error('释放后重按未推进');
    });
    check('节奏模式错音不停止时间轴', function () {
      var e = createRhythmEngine({targets: [{id: 'c', pitch: 60, atMs: 0}], totalMs: 1000});
      e.start(); e.noteOn(61); e.advance(250);
      if (e.state.timeMs !== 250 || e.state.pausedByUser) throw new Error('错音导致时间轴停止');
    });
    check('定位后清除旧目标状态', function () {
      var e = createRhythmEngine({targets: [{id: 'a', pitch: 60, atMs: 0}, {id: 'b', pitch: 64, atMs: 500}], totalMs: 1000});
      e.start(); e.seekMs(500); e.reset();
      if (e.state.timeMs !== 0 || e.liveTargets().length !== 2) throw new Error('重置后目标状态未恢复');
    });
    return checks;
  }

  function renderOfflinePracticeTest() {
    var root = $('maintPracticeTest');
    clear(root);
    var checks = runOfflinePracticeChecks();
    var passed = checks.filter(function (item) { return item.ok; }).length;
    var head = el('div', 'debug-test__head');
    head.appendChild(el('strong', null, '单人练习离线自测'));
    head.appendChild(chip(passed === checks.length ? 'chip--ok' : 'chip--warn', passed + ' / ' + checks.length + ' PASS'));
    root.appendChild(head);
    root.appendChild(el('p', '覆盖等待、节奏、重复音和定位清理；仍不代表真琴输入或实体灯验证。'));
    var list = el('div', 'debug-test__list');
    checks.forEach(function (item) {
      var row = el('div', 'debug-test__row');
      row.appendChild(el('span', null, item.label));
      row.appendChild(el('span', item.ok ? 'chip--ok' : 'chip--warn', item.ok ? 'PASS' : 'FAIL · ' + item.reason));
      list.appendChild(row);
    });
    root.appendChild(list);
  }

  function runOfflineComplexChecks() {
    var checks = [];
    function check(label, fn) {
      try { fn(); checks.push({label: label, ok: true}); }
      catch (error) { checks.push({label: label, ok: false, reason: error.message}); }
    }
    var ni = S.contract.not_implemented || {};
    check('视奏模式有明确的时间轴和输入边界', function () {
      if (!modeCatalog('sight_reading') || !/屏幕键盘|不代表真琴输入/.test(ni.device_io + ' ' + ni.real_midi_parsing)) {
        throw new Error('视奏模式边界缺失');
      }
    });
    check('改谱必须走提案确认流程', function () {
      var endpoints = S.contract.backend_contract_proposal && S.contract.backend_contract_proposal.endpoints || [];
      var hasConfirmGate = endpoints.some(function (item) { return /改谱确认/.test(item.blocking_for || ''); });
      if (!/提案/.test(ni.real_ai_proposal) || !hasConfirmGate) {
        throw new Error('改谱确认门禁缺失');
      }
    });
    check('AI 和自动识谱未伪装成已接入', function () {
      if (!/不调用任何模型/.test(ni.real_ai_proposal) || !/不解析文件内容/.test(ni.real_midi_parsing)) {
        throw new Error('未接入能力边界不明确');
      }
    });
    return checks;
  }

  function renderOfflineComplexTest() {
    var root = $('maintComplexTest');
    clear(root);
    var checks = runOfflineComplexChecks();
    var passed = checks.filter(function (item) { return item.ok; }).length;
    var head = el('div', 'debug-test__head');
    head.appendChild(el('strong', null, '复杂功能边界离线自测'));
    head.appendChild(chip(passed === checks.length ? 'chip--ok' : 'chip--warn', passed + ' / ' + checks.length + ' PASS'));
    root.appendChild(head);
    root.appendChild(el('p', '只验证视奏、改谱、AI 和自动识谱的边界声明；不调用模型、不上传文件、不生成伪造结果。'));
    var list = el('div', 'debug-test__list');
    checks.forEach(function (item) {
      var row = el('div', 'debug-test__row');
      row.appendChild(el('span', null, item.label));
      row.appendChild(el('span', item.ok ? 'chip--ok' : 'chip--warn', item.ok ? 'PASS' : 'FAIL · ' + item.reason));
      list.appendChild(row);
    });
    root.appendChild(list);
  }

  function runOfflineScreenshotChecks() {
    var checks = [];
    function check(label, fn) {
      try { fn(); checks.push({label: label, ok: true}); }
      catch (error) { checks.push({label: label, ok: false, reason: error.message}); }
    }
    var image = null;
    for (var i = 0; i < S.contract.import_channels.length; i++) {
      if (S.contract.import_channels[i].id === 'image') { image = S.contract.import_channels[i]; break; }
    }
    check('截图入口明确是待校对草稿', function () {
      if (!image || image.status !== '未接通' || !/人工校对流程/.test(image.detail)) {
        throw new Error('截图入口状态边界不完整');
      }
    });
    check('截图草稿不直接生成可练版本', function () {
      if (!/不做任何识别/.test(image.detail) || !/草稿 revision/.test(image.next)) {
        throw new Error('截图草稿被描述成直接识谱');
      }
    });
    check('确认前必须经过人工复核', function () {
      if (!/低置信.*人工确认/.test(image.next) || !/批准 revision/.test(image.next)) {
        throw new Error('人工复核门禁未写入契约');
      }
    });
    return checks;
  }

  function renderOfflineScreenshotTest() {
    var root = $('maintScreenshotTest');
    clear(root);
    var checks = runOfflineScreenshotChecks();
    var passed = checks.filter(function (item) { return item.ok; }).length;
    var head = el('div', 'debug-test__head');
    head.appendChild(el('strong', null, '曲谱与截图离线自测'));
    head.appendChild(chip(passed === checks.length ? 'chip--ok' : 'chip--warn', passed + ' / ' + checks.length + ' PASS'));
    root.appendChild(head);
    root.appendChild(el('p', '覆盖截图草稿、人工复核和确认门禁；不代表 OCR 或公网截图流程已接通。'));
    var list = el('div', 'debug-test__list');
    checks.forEach(function (item) {
      var row = el('div', 'debug-test__row');
      row.appendChild(el('span', null, item.label));
      row.appendChild(el('span', item.ok ? 'chip--ok' : 'chip--warn', item.ok ? 'PASS' : 'FAIL · ' + item.reason));
      list.appendChild(row);
    });
    root.appendChild(list);
  }

  function runOfflineDuetChecks() {
    var checks = [];
    function check(label, fn) {
      try { fn(); checks.push({label: label, ok: true}); }
      catch (error) { checks.push({label: label, ok: false, reason: error.message}); }
    }
    check('A/B 分工分别计入个人结果', function () {
      var r = scoreDuet({
        targets: [
          {id: 'a', pitch: 60, atMs: 0, player: 'A'},
          {id: 'b', pitch: 67, atMs: 0, player: 'B'}
        ],
        events: [
          practiceEvent('note_on', {pitch: 60, timeMs: 0, player: 'A'}),
          practiceEvent('note_on', {pitch: 67, timeMs: 0, player: 'B'})
        ]
      });
      if (r.players.A.totals.matched !== 1 || r.players.B.totals.matched !== 1) {
        throw new Error('A/B 个人命中未分别保留');
      }
    });
    check('共享和弦允许任一玩家承担并计入合作分', function () {
      var r = scoreDuet({
        targets: [
          {id: 'c1', pitch: 60, atMs: 0, player: 'shared'},
          {id: 'c2', pitch: 64, atMs: 0, player: 'shared'}
        ],
        events: [
          practiceEvent('note_on', {pitch: 60, timeMs: 0, player: 'A'}),
          practiceEvent('note_on', {pitch: 64, timeMs: 20, player: 'B'})
        ]
      });
      if (!r.shared || r.shared.totals.matched !== 2 || r.cooperation == null) {
        throw new Error('共享和弦没有形成合作结果');
      }
    });
    check('错音归属保留在对应玩家', function () {
      var r = scoreDuet({
        targets: [{id: 'a', pitch: 60, atMs: 0, player: 'A'}],
        events: [practiceEvent('note_on', {pitch: 61, timeMs: 0, player: 'B'})]
      });
      if (r.players.B.totals.extra !== 1 || r.players.A.totals.missed !== 1) {
        throw new Error('错音没有按玩家归因');
      }
    });
    return checks;
  }

  function renderOfflineDuetTest() {
    var root = $('maintDuetTest');
    clear(root);
    var checks = runOfflineDuetChecks();
    var passed = checks.filter(function (item) { return item.ok; }).length;
    var head = el('div', 'debug-test__head');
    head.appendChild(el('strong', null, '同琴双人离线自测'));
    head.appendChild(chip(passed === checks.length ? 'chip--ok' : 'chip--warn', passed + ' / ' + checks.length + ' PASS'));
    root.appendChild(head);
    root.appendChild(el('p', '覆盖 A/B 分工、共享和弦和错音归因；不连接远程玩家或设备。'));
    var list = el('div', 'debug-test__list');
    checks.forEach(function (item) {
      var row = el('div', 'debug-test__row');
      row.appendChild(el('span', null, item.label));
      row.appendChild(el('span', item.ok ? 'chip--ok' : 'chip--warn', item.ok ? 'PASS' : 'FAIL · ' + item.reason));
      list.appendChild(row);
    });
    root.appendChild(list);
  }

  function renderMaint() {
    var d = S.contract.device;
    $('maintDevice').textContent = '设备状态：' + (d.connected ? '已连接' : '未连接')
      + '。' + d.reason + ' 校准版本示例：' + d.calibration_revision + '（' + d.calibration_note + '）';

    var pipeline = $('maintPipeline');
    clear(pipeline);
    var complexChecks = runOfflineComplexChecks();
    var complexPassed = complexChecks.filter(function (item) { return item.ok; }).length;
    var complexReady = complexPassed === complexChecks.length;
    var practiceChecks = runOfflinePracticeChecks();
    var practicePassed = practiceChecks.filter(function (item) { return item.ok; }).length;
    var practiceReady = practicePassed === practiceChecks.length;
    var duetChecks = runOfflineDuetChecks();
    var duetPassed = duetChecks.filter(function (item) { return item.ok; }).length;
    var duetReady = duetPassed === duetChecks.length;
    var screenshotChecks = runOfflineScreenshotChecks();
    var screenshotPassed = screenshotChecks.filter(function (item) { return item.ok; }).length;
    var screenshotReady = screenshotPassed === screenshotChecks.length;
    var steps = [
      ['01', '质检', '先验证设备在线、USB MIDI、88 键、三踏板、176 灯和人眼确认；ACK 不能替代实体灯目测。', d.connected ? '待现场执行' : '当前阻塞：设备未连接', d.connected ? 'ready' : 'blocked'],
      ['02', '基础 Demo', '设备未接入时只验证界面、音条、声音、暂停、停止、循环和模拟时钟；不得写成真琴通过。', '可离线验证 · 模拟证据', 'simulated'],
      ['03', '单人练习', '按等待、节奏、认键、踏板顺序验证目标推进、错音、重复音、长音、休止、暂停和重启。', practiceReady ? '可离线验收 · 单人自测 PASS' : '离线自测 ' + practicePassed + ' / ' + practiceChecks.length + ' 通过', practiceReady ? 'ready' : 'blocked'],
      ['04', '曲谱与截图', '验证 MIDI、截图草稿、人工标注、midi-preview-v1、确认门禁和不可变版本。', screenshotReady ? '可离线验收 · 截图契约 PASS' : '离线自测 ' + screenshotPassed + ' / ' + screenshotChecks.length + ' 通过', screenshotReady ? 'ready' : 'blocked'],
      ['05', '同琴双人', '两人共用一台钢琴，通过 A/B 当前玩家切换记录个人分和合作分；不做联网房间。', duetReady ? '可离线验收 · 双人自测 PASS' : '离线自测 ' + duetPassed + ' / ' + duetChecks.length + ' 通过', duetReady ? 'ready' : 'blocked'],
      ['06', '复杂功能', '最后再做视奏、改谱、AI 提案和自动识谱；任何未完成能力都保持明确未接入。', complexReady ? '边界自测 PASS · 仍有能力未接入' : '边界自测 ' + complexPassed + ' / ' + complexChecks.length + ' 通过', complexReady ? 'simulated' : 'blocked']
    ];
    steps.forEach(function (step) {
      var item = el('div', 'debug-step debug-step--' + step[4]);
      item.appendChild(el('span', 'debug-step__num', step[0]));
      var body = el('div');
      body.appendChild(el('div', 'debug-step__title', step[1]));
      body.appendChild(el('p', 'debug-step__detail', step[2]));
      item.appendChild(body);
      item.appendChild(el('span', 'debug-step__state', step[3]));
      pipeline.appendChild(item);
    });

    renderOfflineDemoTest();
    renderOfflinePracticeTest();
    renderOfflineScreenshotTest();
    renderOfflineDuetTest();
    renderOfflineComplexTest();

    var list = $('maintList');
    clear(list);
    (S.contract.maintenance.entries || []).forEach(function (e) {
      var item = el('div', 'item');
      var top = el('div', 'item__top');
      top.appendChild(el('span', 'item__title', e.label));
      top.appendChild(chip('chip--warn', e.status));
      item.appendChild(top);
      item.appendChild(el('p', 'note', e.detail));
      list.appendChild(item);
    });

    var box = $('maintMapping');
    clear(box);
    var mi = S.contract.maintenance.mapping_issue;
    box.appendChild(el('p', 'note note--first', mi.question));
    mi.branches.forEach(function (br) {
      var item = el('div', 'item');
      var top = el('div', 'item__top');
      top.appendChild(el('span', 'item__title', br.label));
      top.appendChild(chip('chip--cyan', br.kind));
      item.appendChild(top);
      var b = el('button', 'btn--sm', '选这一种');
      b.type = 'button';
      var out = el('div');
      b.addEventListener('click', function () {
        clear(out);
        var fb = el('div', 'feedback feedback--info');
        fb.textContent = br.explain;
        out.appendChild(fb);
        var dl = el('dl', 'kv');
        dl.style.marginTop = '10px';
        kvRow(dl, '产出', br.produces);
        kvRow(dl, '绝不做', br.never);
        out.appendChild(dl);
        if (br.id === 'led') {
          var m = Music.ledMappingFor();
          out.appendChild(el('p', 'note note--warn', 'LED 映射当前状态：' + m.reason));
        }
      });
      item.appendChild(b);
      item.appendChild(out);
      box.appendChild(item);
    });
    box.appendChild(el('p', 'note note--warn',
      '这两条路的产出完全不同：一个是设备输入设置诊断，一个是设备 LED 校准。'
      + '两个都不会移调你的曲库，也不会创建任何 score revision。'));
  }

  // ═════════════ 启动 ═════════════

  function bindStatic() {
    Array.prototype.forEach.call($('tabs').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () {
        var name = b.dataset.screen;
        if (name === 'practice') { openPractice(); return; }
        show(name);
        if (name === 'library') { renderLibrary(); }
        if (name === 'lessons') { renderLessons(); }
        if (name === 'home') { renderHome(); }
      });
    });

    $('btnMaint').addEventListener('click', function () { show('maint'); renderMaint(); });
    $('btnBackHome').addEventListener('click', function () { show('home'); renderHome(); });
    $('btnBackLib').addEventListener('click', function () { show('library'); renderLibrary(); });

    $('btnAsk').addEventListener('click', function () { runSearch($('askInput').value); });
    $('btnAskExample').addEventListener('click', function () {
      $('askInput').value = S.contract.search_demo.example_query;
      runSearch($('askInput').value);
    });

    $('libSearch').addEventListener('input', function () {
      libFilter.text = this.value;
      renderLibrary();
    });
    Array.prototype.forEach.call($('libHandFilter').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () {
        libFilter.hand = b.dataset.hand;
        Array.prototype.forEach.call($('libHandFilter').querySelectorAll('button'), function (o) {
          o.setAttribute('aria-pressed', String(o === b));
        });
        renderLibrary();
      });
    });

    Array.prototype.forEach.call(document.querySelectorAll('[data-zoom]'), function (b) {
      b.addEventListener('click', function () {
        S.zoom = b.dataset.zoom === 'in' ? Math.min(0.4, S.zoom * 1.5) : Math.max(0.015, S.zoom / 1.5);
        renderRoll();
      });
    });
    $('btnSelClear').addEventListener('click', function () {
      S.selection = null;
      S.loop = null;
      S.store.discard();
      renderRoll();
      renderEdit();
    });
    $('btnSelLoop').addEventListener('click', function () {
      if (!S.selection) { updateSelInfo(); return; }
      S.loop = {
        scoreId: S.scoreId,
        revisionId: S.store.currentId(),
        startTick: S.selection.startTick,
        endTick: S.selection.endTick
      };
      S.practice.loopOn = true;
      S.practice.ctxKey = null;       // 强制下次进练习页重建
      updateSelInfo();
    });
    bindRollDrag();

    $('prScoreSel').addEventListener('change', function () {
      S.practice.scoreId = this.value;
      buildEngine();
      setFeedback('已切到《' + practiceScore().title + '》，练习会话已重建。', 'info');
      renderPractice();
    });
    Array.prototype.forEach.call($('prMode').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () {
        S.practice.mode = b.dataset.mode;
        buildEngine();
        setFeedback('已切到' + MODE_TITLES[S.practice.mode] + '。按「开始」。', 'info');
        renderPractice();
      });
    });
    Array.prototype.forEach.call($('prHand').querySelectorAll('button'), function (b) {
      b.addEventListener('click', function () {
        S.practice.hand = b.dataset.hand;
        buildEngine();
        setFeedback('手别切到 ' + handLabel(S.practice.hand)
          + '。目标只按这只手算，另一只手不参与判定。', 'info');
        renderPractice();
      });
    });
    $('btnPrLoop').addEventListener('click', function () {
      S.practice.loopOn = !S.practice.loopOn;
      buildEngine();
      renderPractice();
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-kbd]'), function (b) {
      b.addEventListener('click', function () {
        setKbdLow(S.practice.kbdLow + parseInt(b.dataset.kbd, 10));
      });
    });
    $('btnPrAi').addEventListener('click', toggleAi);
    $('btnPrAiClose').addEventListener('click', closeAi);
    $('btnPrAudio').addEventListener('click', function () {
      Audio.unlock();
      setFeedback('浏览器合成音已开启。这是浏览器在发声，不是钢琴发声。', 'info');
      renderPractice();
    });

    // 88 键总览点一下就把局部键盘移过去。键盘操作走下面的低/高八度按钮。
    $('miniKeys').addEventListener('pointerdown', function (ev) {
      var r = this.getBoundingClientRect();
      if (!r.width) { return; }
      var whites = Music.keys().filter(function (k) { return !k.black; });
      var wi = Math.round(((ev.clientX - r.left) / r.width) * whites.length);
      var k = whites[Math.max(0, Math.min(wi, whites.length - 1))];
      setKbdLow(k.midi - Math.floor(S.practice.kbdSpan / 2));
    });

    // 顶条 sticky 的 top 依赖 appbar 实测高度，转屏/改字号都要重算
    window.addEventListener('resize', function () {
      if (S.screen === 'practice') { renderPractice(); }
    });

    $('btnPedal').addEventListener('click', togglePedal);
    $('btnPrStart').addEventListener('click', startPractice);
    $('btnPrPause').addEventListener('click', function () {
      var p = S.practice;
      if ((p.mode === 'rhythm' || p.mode === 'sight_reading' || p.mode === 'duet') && p.engine) {
        if (p.engine.state.pausedByUser) {
          p.engine.resume();
          // 关键：切后台时 timer 被清掉了，只把 running 改回 true 时钟并不会走。
          // 这里必须重建；startRhythmTimer 内部先 stopTimer，所以不会出现两个。
          startRhythmTimer();
          setFeedback('继续。时间从 ' + (p.engine.state.timeMs / 1000).toFixed(1)
            + 's 接着走，计数不清零。', 'info');
        } else {
          p.engine.pauseByUser();
          // 和定位、进 AI 区走**同一套**清理：timer、绘制帧、已排程的声音、
          // 屏幕上按着的键一起清。只 stopTimer() + Audio.stopAll() 会把 held
          // 留在屏幕上（独立复核的反例：暂停后 held 仍为 1）。
          // 清理是静默的：不记重按、不记错音、不推进目标、不改时间轴位置。
          resetPracticeRuntime();
          setFeedback(p.engine.state.message, 'info');
        }
      } else if (p.mode === 'demo') {
        var n = resetPracticeRuntime();
        setFeedback('演示已停止，已取消 ' + n + ' 个还没播完的音。', 'info');
      }
      renderPractice();
    });
    $('btnPrReset').addEventListener('click', function () {
      var n = resetPracticeRuntime();
      buildEngine();
      setFeedback('已重来' + (n ? '，取消了 ' + n + ' 个还在排队的音。' : '。'), 'info');
      renderPractice();
    });

    // 切后台就停掉模拟时钟，不在后台空转
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        resetPracticeRuntime();     // 定时器 + 已排程的声音 + 屏幕按键一起清
        if (S.practice.engine && S.practice.engine.kind === 'rhythm') {
          S.practice.engine.pauseByUser();
        }
        if (S.screen === 'practice') { renderPractice(); }
      }
    });
    window.addEventListener('pagehide', resetPracticeRuntime);
  }

  function boot() {
    $('simbarText').textContent = SIM_NOTICE;
    Adapter.load().then(function (res) {
      S.contract = res.data;
      S.source = res.source;
      S.sourceReason = res.reason || '';
      S.practice.scoreId = (S.contract.scores[0] || {}).id;
      $('simbarText').textContent = SIM_NOTICE
        + ' · 数据来自' + (res.source === 'file' ? ' fixture 文件' : '内置同源副本');
      bindStatic();
      buildEngine();
      renderHome();
      renderLibrary();
      renderLessons();
      show('home');
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

}(typeof globalThis !== 'undefined' ? globalThis : this));
