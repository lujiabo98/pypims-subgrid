"""Installed Carlisle postprocessing / 已安装 Carlisle 后处理入口。"""
import sys
from pypims.cli import main
if __name__ == "__main__":
    sys.argv[1:1] = ["carlisle", "postprocess"]
    main()
