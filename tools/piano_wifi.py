#!/usr/bin/env python3
"""两组 Wi-Fi 配置的管理入口。

用法（在项目根目录执行）：
    python tools/piano_wifi.py status            查看两槽状态，不改任何东西
    python tools/piano_wifi.py save --slot 2     保存一组配置到槽2，当前网络不动
    python tools/piano_wifi.py try --slot 2      试切到槽2，失败自动回退
    python tools/piano_wifi.py clear             清掉服务器内存里暂存的待下发配置

口令只用无回显输入读取，不接受命令行参数：不会进 shell 历史、终端回显或命令审计。
口令经 TLS 交给后端后只存在服务进程内存里，不落库、不进命令参数、不写日志；
设备用自己的鉴权通道取一次，心跳报出该槽 SSID 已落盘后服务器立即清除。
"""
import argparse
import base64
import getpass
import json
import os
import subprocess
import sys
from pathlib import Path

DEVICE = os.environ.get('PIANO_DEVICE_ID', '<your-device-id>')
SSH_TARGET = os.environ.get('PIANO_SSH_TARGET', '<your-ssh-host>')
CRED_FILE = os.environ.get('PIANO_ADMIN_CRED_FILE', 'PianoLights/credentials/piano-admin.txt')

RESULT_TEXT = {0: '没有试切记录', 1: '试切中，等待设备确认', 2: '已确认', 3: '已回退'}


def admin_login_payload():
    path = Path(os.environ['LOCALAPPDATA']) / CRED_FILE
    fields = dict(x.split(': ', 1) for x in path.read_text().splitlines() if ': ' in x)
    return base64.b64encode(json.dumps(
        {'username': fields['Username'], 'password': fields['Password']}).encode()).decode()


def run_remote(steps):
    """在服务器 loopback 上按顺序发这些管理请求。steps 里可以带口令，绝不打印。"""
    code = '''# -*- coding: utf-8 -*-
import json,base64,urllib.request,urllib.error
base='http://127.0.0.1:9310';h={'Content-Type':'application/json','Origin':base}
o=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(method,path,body=None):
 req=urllib.request.Request(base+path,method=method,
     data=None if body is None else json.dumps(body).encode(),headers=h)
 try:
  r=o.open(req,timeout=25);return r,json.loads(r.read())
 except urllib.error.HTTPError as e:
  return e,{'error':json.loads(e.read() or b'{}').get('detail','HTTP %d'%e.code)}
r,l=call('POST','/admin/login',json.loads(base64.b64decode(%CRED%)))
h['Cookie']=r.headers['Set-Cookie'].split(';')[0];h['X-CSRF-Token']=l['csrf_token']
out=[]
for method,path,body in json.loads(base64.b64decode(%STEPS%)):
    r,data=call(method,path,body)
    out.append({'path':path,'status':getattr(r,'status',getattr(r,'code',0)),'data':data})
    if isinstance(data,dict) and data.get('error'):
        break
print(json.dumps(out,ensure_ascii=False))
'''
    code = (code.replace('%CRED%', repr(admin_login_payload()))
                .replace('%STEPS%', repr(base64.b64encode(json.dumps(steps).encode()).decode())))
    proc = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', SSH_TARGET,
                           'python3', '-'], input=code.encode('utf-8'), capture_output=True)
    text = proc.stdout.decode('utf-8', 'replace').strip().splitlines()
    if proc.returncode != 0 or not text:
        sys.stderr.write(proc.stderr.decode('utf-8', 'replace'))
        raise SystemExit('管理接口调用失败')
    return json.loads(text[-1])


def show_status():
    for entry in run_remote([['GET', '/admin/overview', None],
                             ['GET', f'/admin/devices/{DEVICE}/wifi', None]]):
        if entry['path'].endswith('/overview'):
            dev = next(d for d in entry['data']['devices'] if d['device_id'] == DEVICE)
            slots = dev.get('wifi_slots')
            print(f"设备 {DEVICE}  固件 {dev.get('app_version') or '未上报'}  "
                  f"最后心跳 {dev.get('seconds_since_seen')} 秒前")
            if not slots:
                print('  设备还没上报两槽状态（0.1.18 之前的固件没有这个能力）')
                continue
            print(f"  槽1 SSID: {slots.get('ssid1') or '未登记'}")
            print(f"  槽2 SSID: {slots.get('ssid2') or '未登记'}")
            print(f"  首选: 槽{slots.get('preferred')}   已确认可用: "
                  f"{('槽%d' % slots['confirmed']) if slots.get('confirmed') else '还没有确认过'}")
            print(f"  正在试切: {('槽%d' % slots['pending']) if slots.get('pending') else '无'}   "
                  f"当前连接: 槽{slots.get('active')}")
            print(f"  最近试切结果: {RESULT_TEXT.get(slots.get('last_result'), '未知')}")
        else:
            staged = entry['data']
            print('  服务器暂存: ' + ('无' if not staged.get('staged') else
                  f"槽{staged['slot']} / {staged['ssid']} / {staged['expires_in_s']} 秒后过期"))


def stage_and_command(slot, switch_now, cred_file=None):
    if cred_file:
        # 非交互路径：只从受控凭据目录读，仍然不经过命令行参数，也不回显。
        item = json.loads(Path(cred_file).read_text(encoding='utf-8'))
        ssid, password = item['ssid'].strip(), item['password']
        print(f'从受控凭据文件读取槽{slot} 配置：SSID {ssid}（口令不回显）')
    else:
        ssid = input('SSID: ').strip()
        password = getpass.getpass('口令（不回显）: ')
        confirm = getpass.getpass('再输入一次: ')
        if password != confirm:
            raise SystemExit('两次输入不一致，什么都没提交')
    if not ssid:
        raise SystemExit('SSID 不能为空')
    if not 8 <= len(password) <= 63:
        raise SystemExit('口令长度需在 8-63 位之间')

    action = ('try' if switch_now else 'save') + str(slot)
    steps = [['POST', f'/admin/devices/{DEVICE}/wifi',
              {'slot': slot, 'ssid': ssid, 'password': password}],
             ['POST', f'/admin/devices/{DEVICE}/commands',
              {'type': 'wifi_slot', 'param': action, 'ttl_s': 600}]]
    for entry in run_remote(steps):
        data = entry['data']
        if isinstance(data, dict) and data.get('error'):
            raise SystemExit('失败：' + str(data['error']))
    # 提交过的口令到此为止，不回显也不返回。
    print(f"已提交槽{slot}（SSID {ssid}）并下发 {action}。")
    print('等设备下次心跳领走命令，然后用 status 看结果。'
          if not switch_now else
          '设备切网期间会短暂离线；确认或回退结果用 status 查看。')


def main():
    parser = argparse.ArgumentParser(description='两组 Wi-Fi 配置管理入口')
    parser.add_argument('action', choices=['status', 'save', 'try', 'clear'])
    parser.add_argument('--slot', type=int, choices=[1, 2])
    parser.add_argument('--cred-file', help='受控凭据 JSON（含 ssid/password），用于非交互执行')
    args = parser.parse_args()

    if args.action == 'status':
        show_status()
        return
    if args.action == 'clear':
        run_remote([['DELETE', f'/admin/devices/{DEVICE}/wifi', None]])
        print('已清除服务器内存里暂存的待下发配置')
        return
    if args.slot is None:
        raise SystemExit('save / try 需要 --slot 1 或 --slot 2')
    if args.action == 'try':
        print('试切会让设备离开当前网络。确认前不改首选，失败会自动回退。')
        if input('继续？输入 yes 确认: ').strip() != 'yes':
            raise SystemExit('已取消')
        # 切的是设备上已经存好的那一组，不需要口令，也就不再暂存一次。
        for entry in run_remote([['POST', f'/admin/devices/{DEVICE}/commands',
                                  {'type': 'wifi_slot', 'param': 'try' + str(args.slot),
                                   'ttl_s': 600}]]):
            if isinstance(entry['data'], dict) and entry['data'].get('error'):
                raise SystemExit('失败：' + str(entry['data']['error']))
        print(f'已下发 try{args.slot}。设备切网期间会短暂离线；'
              f'确认或回退结果用 status 查看。')
        return
    stage_and_command(args.slot, switch_now=False, cred_file=args.cred_file)


if __name__ == '__main__':
    main()
