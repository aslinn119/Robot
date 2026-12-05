"""Read-only module terminal fault watcher. Does not register an executor instance."""
import argparse,json,os,sys,time
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

def format_notice(row):
    lines=[f"[{row['module']} 故障提示] {row.get('at') or ''} {row.get('code') or ''}",row['message']]
    if row.get('command_id'):lines.append('任务：'+row['command_id']+' / '+(row.get('command_type') or ''))
    for diff in row.get('differences',[]):lines.append(f"字段 {diff['field']}：原命令={json.dumps(diff['expected'],ensure_ascii=False)}；回执={json.dumps(diff['actual'],ensure_ascii=False)}")
    return '\n'.join(lines)

def main():
    p=argparse.ArgumentParser(description='只读监听自己模块的 C 故障提示；不注册实例、不执行任务')
    p.add_argument('--module',required=True,choices=['A','B','D'])
    p.add_argument('--server',default=os.environ.get('ROBAN_BASE_URL','http://127.0.0.1:8780'))
    p.add_argument('--once',action='store_true',help='查询一次后退出')
    a=p.parse_args();token=os.environ.get('ROBAN_TOKEN_'+a.module,'')
    if not token:p.error('请在当前终端设置对应 ROBAN_TOKEN_'+a.module+'；不要使用 C 令牌，也不要把令牌写入命令参数。')
    seen=set();service=None;last_error=None
    print(f'监听 {a.module} 故障提示（只读，每 2 秒查询；Ctrl+C 退出）。历史提示不代表故障仍未解决。',flush=True)
    try:
        while True:
            try:
                req=Request(a.server.rstrip('/')+'/api/v1/modules/'+a.module+'/notices',headers={'Authorization':'Bearer '+token})
                with urlopen(req,timeout=5) as r:body=json.load(r)
                if not body.get('ok'):raise ValueError('响应状态无效')
                data=body['data']
                if service and service!=data['server_instance_id']:print('[C 已重启] 请客户端生成新实例号并重新连接。',flush=True)
                if service!=data['server_instance_id']:seen.clear()
                service=data['server_instance_id']
                if last_error:print('[连接恢复] 故障提示通道恢复。',flush=True)
                last_error=None
                for row in data['notices']:
                    if row['id'] not in seen:print(format_notice(row)+'\n',flush=True);seen.add(row['id'])
                if len(seen)>2000:seen={row['id'] for row in data['notices']}
                if a.once:return 0
            except (HTTPError,URLError,TimeoutError,OSError,ValueError,KeyError) as e:
                code=e.code if isinstance(e,HTTPError) else type(e).__name__
                text={401:'本模块令牌无效，请核对。',403:'无权读取该模块提示，请使用本模块令牌。',503:'裁判可能尚未升级，请 C 核对后端版本。'}.get(code,'无法读取 C 故障通道，请检查服务和网络。')
                if last_error!=code:print(f'[提示通道异常 {code}] {text}',flush=True)
                last_error=code
                if a.once:return 1
            time.sleep(2)
    except KeyboardInterrupt:return 0
if __name__=='__main__':sys.exit(main())
