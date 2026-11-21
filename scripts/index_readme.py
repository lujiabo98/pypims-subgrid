"""Render repository-relative README links for package-index metadata.
将仓库 README 的相对链接转换为包索引可访问的绝对链接。
"""
import re


def render(text):
    def link(match):
        target=match.group(2)
        if '://' in target or target.startswith('#'):return match.group(0)
        base='https://raw.githubusercontent.com/lujiabo98/pypims-subgrid/main/' if match.group(1).startswith('!') else 'https://github.com/lujiabo98/pypims-subgrid/blob/main/'
        return match.group(1)+'('+base+target+')'
    return re.sub(r'(!?\[[^\]]*\])\(([^)]+)\)',link,text)
