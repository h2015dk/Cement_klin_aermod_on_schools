"""以環境部空氣品質模式支援中心 .TER 地形檔（10 km 網格、100 m 間距、含 terrain 與 hill）
取代 AERMAP：受體與煙囪位置換算到 TM2 後，在 .TER 格點上雙線性內插高程與山丘高度。"""
import re
from pathlib import Path
import numpy as np

CELL = 10000.0
STEP = 100.0
N = 101


def cell_code(e, n):
    return f"{int(e // CELL) * 10:03d}{int(n // CELL) * 10:04d}"


class TerSet:
    def __init__(self, ter_dir):
        self.files = {}
        for p in Path(ter_dir).glob("*"):
            m = re.search(r"(\d{7})\.TER$", p.name, re.I)
            if m:
                self.files[m.group(1)] = p
        self.cache = {}

    def grid(self, code):
        if code not in self.cache:
            p = self.files.get(code)
            if p is None:
                self.cache[code] = None
            else:
                a = np.loadtxt(p, skiprows=1)
                x0, y0 = a[:, 0].min(), a[:, 1].min()
                z = np.zeros((N, N))
                h = np.zeros((N, N))
                i = np.rint((a[:, 0] - x0) / STEP).astype(int)
                j = np.rint((a[:, 1] - y0) / STEP).astype(int)
                z[j, i], h[j, i] = a[:, 2], a[:, 3]
                self.cache[code] = (x0, y0, z, h)
        return self.cache[code]

    def sample(self, e, n):
        """回傳 (terrain, hill, cell_code, found)"""
        code = cell_code(e, n)
        g = self.grid(code)
        if g is None:
            return 0.0, 0.0, code, False
        x0, y0, z, h = g
        fx, fy = (e - x0) / STEP, (n - y0) / STEP
        i0, j0 = min(int(fx), N - 2), min(int(fy), N - 2)
        tx, ty = fx - i0, fy - j0

        def bil(a):
            return ((1 - tx) * (1 - ty) * a[j0, i0] + tx * (1 - ty) * a[j0, i0 + 1]
                    + (1 - tx) * ty * a[j0 + 1, i0] + tx * ty * a[j0 + 1, i0 + 1])
        zt = float(bil(z))
        ht = max(float(bil(h)), zt)
        return zt, ht, code, True
