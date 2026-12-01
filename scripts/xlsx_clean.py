# 一次性清洗脚本：openpyxl 读不了带 dataValidation id 的 xlsx
# 用法：python xlsx_clean.py <源文件> <目标文件>
import re
import sys
import zipfile
from pathlib import Path

src = Path(sys.argv[1] if len(sys.argv) > 1 else r"<DESKTOP>\工作记录.xlsx")
dst = Path(sys.argv[2] if len(sys.argv) > 2 else "工作记录_clean.xlsx")

pat = re.compile(r'(<dataValidation\b[^>]*?)\s+id="[^"]*"')
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        data = zin.read(item.filename)
        if item.filename.startswith("xl/worksheets/") and item.filename.endswith(".xml"):
            text = data.decode("utf-8", "replace")
            text, n = pat.subn(r"\1", text)
            if n:
                print("cleaned", n, "in", item.filename)
            data = text.encode("utf-8")
        zout.writestr(item, data)
print("written:", dst)
