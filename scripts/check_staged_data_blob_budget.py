"""Reject oversized staged market blobs before committing or pushing.

GitHub rejects individual new Git objects over 100 MiB. Check the exact index
objects, not the worktree or compressed network size. This is diagnostic only:
it does not delete, truncate or otherwise modify data.
"""
from pathlib import Path
import subprocess
import os

HARD_LIMIT=100*1024*1024


def staged_data_sizes(cwd=None):
    paths=subprocess.check_output(['git','diff','--cached','--name-only','-z','--diff-filter=ACMR','--','data/'],cwd=cwd).split(b'\0')
    result=[]
    for raw in paths:
        if not raw:continue
        path=os.fsdecode(raw)
        size=int(subprocess.check_output(['git','cat-file','-s',':'+path],cwd=cwd).strip())
        result.append((path,size))
    return sorted(result,key=lambda p:(-p[1],p[0]))


def check_staged_data(cwd=None,limit=HARD_LIMIT):
    sizes=staged_data_sizes(cwd)
    oversized=[(path,size) for path,size in sizes if size>=limit]
    return {'checked':len(sizes),'largest':sizes[0] if sizes else None,'oversized':oversized,'limit_bytes':limit}


def main():
    result=check_staged_data();print('Staged market Git blob budget:',result)
    if result['oversized']:
        raise SystemExit('Market publication blocked: exact staged data blob exceeds GitHub safe size limit; no data was altered')

if __name__=='__main__':main()
