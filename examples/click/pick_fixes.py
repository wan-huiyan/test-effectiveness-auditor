"""Run inside a clone: print the newest N non-merge commits whose subject says fix and that
change a .py file under src/. N is the first argument, 10 by default."""
import re, subprocess, sys
def git(*a): return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout
n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
picked = 0
for line in git("log", "--no-merges", "--format=%H%x09%cs%x09%s").splitlines():
    sha, date, subject = line.split("\t", 2)
    if not re.search(r"\bfix(es|ed)?\b", subject, re.I):
        continue
    files = git("diff", "--no-renames", "--name-only", f"{sha}^", sha).split()
    if not any(f.startswith("src/") and f.endswith(".py") for f in files):
        continue
    print(sha, date, subject, sep="\t")
    picked += 1
    if picked == n:
        break
