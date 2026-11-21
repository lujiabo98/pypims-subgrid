"""Installed command line for backend discovery and frozen Carlisle workflows.
安装包命令行：后端识别、冻结 Carlisle 运行及后处理。
"""
import argparse
import json


def main():
    parser=argparse.ArgumentParser(prog='pypims-subgrid')
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('info')
    smoke=commands.add_parser('smoke')
    smoke.add_argument('--case',required=True)
    smoke.add_argument('--backend',choices=['cpu','gpu','mgpu'],required=True)
    smoke.add_argument('--threads',type=int)
    smoke.add_argument('--devices',nargs='+',type=int)
    smoke.add_argument('--ratio',type=int,choices=[1,2],default=2)
    carlisle=commands.add_parser('carlisle').add_subparsers(dest='action',required=True)
    run=carlisle.add_parser('run')
    for arg in ('bundle','manifest','case'):
        run.add_argument('--'+arg,required=True)
    run.add_argument('--resolution',type=int,choices=[25,50,100,200],required=True)
    run.add_argument('--backend',choices=['cpu','gpu','mgpu'],required=True)
    run.add_argument('--threads',type=int)
    run.add_argument('--devices',nargs='+',type=int)
    run.add_argument('--duration',type=int,choices=[900,245700],default=245700)
    run.add_argument('--prepare-only',action='store_true')
    post=carlisle.add_parser('postprocess')
    for arg in ('runs-index','reference-manifest','output'):
        post.add_argument('--'+arg,required=True)
    post.add_argument('--observations-manifest')
    post.add_argument('--language',choices=['en','zh-CN','both'],default='both')
    post.add_argument('--font-zh')
    args=parser.parse_args()
    if args.command=='info':
        from . import flood
        result={k:flood.backend_info(k) for k in ('cpu','cuda')}
    elif args.command=='smoke':
        from .smoke import run
        result=run(args.case,args.backend,args.threads,args.devices,args.ratio)
    elif args.action=='run':
        from .carlisle import run_case
        result=run_case(args.bundle,args.manifest,args.resolution,args.case,args.backend,
                        args.threads,args.devices,args.duration,args.prepare_only)
    else:
        from .postprocess import evaluate
        result=evaluate(args.runs_index,args.reference_manifest,args.output,
                        args.observations_manifest,args.language,args.font_zh)
    # JSON also works when redirected through a non-UTF-8 Windows console.
    # JSON 在非 UTF-8 的 Windows 重定向终端中也应可写入。
    print(json.dumps(result,indent=2,ensure_ascii=True))


if __name__=='__main__':
    main()
