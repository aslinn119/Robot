"""从隔离候选根目录执行。只调用只读入口，逐项保存日志，未命中不提前终止。"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, choices=range(3,13), default=12)
    parser.add_argument('--preview', action='store_true', help='仅核查三个 CLI 预览，不访问 ROS')
    args=parser.parse_args()
    script=Path('robot_strategy/scripts/gaze_action.py')
    compare=Path(__file__).with_name('compare_live.py')
    if not script.is_file() or not compare.is_file():
        parser.error('请在已应用补丁的候选根目录运行，并保留同目录的 compare_live.py')
    jobs=[] if args.preview else [('same-frame',[str(compare),'--seconds',str(args.seconds)])]
    for backend in ('hog320','hog640','haar'):
        flags=[str(script),'look_at_person','--gaze-backend',backend]
        if not args.preview:
            flags+=['--probe','--max-seconds',str(args.seconds)]
        jobs.append((backend,flags))
    folder=Path('F01-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    folder.mkdir()
    print('记录目录',folder.resolve(),flush=True)
    failed=[]
    for label,flags in jobs:
        print(label,'预览' if args.preview else '请依次正对、左右转脸、离开、回到中间',flush=True)
        try:
            run=subprocess.run([sys.executable,'-u']+flags,capture_output=True,
                               timeout=args.seconds+12,encoding='utf8',errors='replace')
        except subprocess.TimeoutExpired as exc:
            failed.append(label)
            (folder/(label+'.timeout')).write_bytes((exc.stdout or b'')+b'\n'+(exc.stderr or b''))
            print(label,'进程超时')
            continue
        (folder/(label+'.log')).write_text(run.stdout,encoding='utf8')
        (folder/(label+'.err')).write_text(run.stderr,encoding='utf8')
        if run.returncode:
            failed.append(label)
        for line in run.stdout.splitlines():
            try:
                row=json.loads(line)
            except ValueError:
                continue
            if isinstance(row,dict) and ('method' in row or row.get('status') not in ('face_sample',None)):
                print(line)
        if run.stderr:
            print(run.stderr[-500:])
    print('需复查的项目',failed)
    return int(bool(failed))


if __name__=='__main__':
    sys.exit(main())
