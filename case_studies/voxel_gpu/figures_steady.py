"""Pictures of the steady voxel flow for slides_results.py: solves the buck board at 2m/s (LVEL, with
obstacles) and in still air once, keeps the fields in _fields/ (not in git), then draws.

    python case_studies/voxel_gpu/figures_steady.py
"""
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CACHE = HERE / "_fields"
sys.path[:0] = [str(HERE), str(REPO)]


def solve(name, **air):
    f = CACHE / name
    if f.exists():
        return
    from kitherm import project as P
    from voxel import steady as ST
    base = P.load(str(REPO / "examples/buck_dcdc/buck_dcdc.thermal.json"))
    keep, energy = {}, ST.steady_energy_dev

    def capture(dom, flow, *a, **k):
        r = energy(dom, flow, *a, **k)
        keep.update(dom=dom, th=r[0], flow=flow)
        return r
    ST.steady_energy_dev = capture
    try:
        ST.run_steady(dict(base, airflow=dict(dict(enabled=True, inlet="-x", method="simulation"), **air)), h=0.8e-3)
    finally:
        ST.steady_energy_dev = energy
    dom, (u, v, w) = keep["dom"], keep["flow"]
    g = dom["grid"]
    mid = lambda q, ax: 0.5 * (q.take(range(1, q.shape[ax]), ax) + q.take(range(q.shape[ax] - 1), ax))
    CACHE.mkdir(exist_ok=True)
    np.savez_compressed(f, xf=g.xf, yf=g.yf, zf=g.zf, T=(keep["th"] + dom["T_in"]).astype(np.float32), fluid=dom["fluid"],
                        blocked=dom["blocked"], zb=dom["raster"].frame["z_shift"],
                        sp=np.sqrt(mid(u, 2) ** 2 + mid(v, 1) ** 2 + mid(w, 0) ** 2).astype(np.float32))


solve("f_lvel.npz", speed_m_s=2.0, turbulence="lvel", obstacles={"enabled": True})
solve("f_still.npz", speed_m_s=0.0, buoyancy=True, turbulence="laminar", obstacles={"enabled": False})
plt.rcParams.update({"font.family": ["Helvetica Neue", "Arial", "DejaVu Sans"], "font.size": 11, "axes.edgecolor": "#d9dee7",
                     "text.color": "#1d2330", "axes.labelcolor": "#667085", "xtick.color": "#667085", "ytick.color": "#667085"})
def load(f):
    d = dict(np.load(CACHE / f)); z=float(d["zb"]); return d,d["xf"]*1e3,d["yf"]*1e3,(d["zf"]-z)*1e3
def side(ax,d,x,z,j,vmax):
    v=np.ma.masked_where(~d["fluid"][:,j],d["sp"][:,j]); m=ax.pcolormesh(x,z,v,cmap="Blues",vmin=0,vmax=vmax,rasterized=True)
    so=(~d["fluid"][:,j])&(~d["blocked"][:,j]); ax.pcolormesh(x,z,np.ma.masked_where(~so,np.ones(so.shape)),cmap=matplotlib.colors.ListedColormap(["#c2410c"]),rasterized=True)
    b=d["blocked"][:,j]; ax.pcolormesh(x,z,np.ma.masked_where(~b,np.ones(b.shape)),cmap=matplotlib.colors.ListedColormap(["#667085"]),rasterized=True)
    ax.set_aspect("equal"); ax.set_xlabel("along the flow (mm)"); ax.set_ylabel("height (mm)"); return m
d,x,y,z=load("f_lvel.npz"); yc=(y[1:]+y[:-1])/2; j=abs(yc-16).argmin()
fig,ax=plt.subplots(figsize=(7.4,3.2)); m=side(ax,d,x,z,j,2.6); ax.set_xlim(-45,90); ax.set_ylim(-10,22); fig.colorbar(m,ax=ax,label="air speed (m/s)",shrink=.75,pad=.02)
ax.annotate("C1, 10.5mm tall",(18,12),(30,17.5),color="#1d2330",bbox=dict(fc="white",ec="none",pad=2),arrowprops=dict(arrowstyle="-",color="#667085"))
fig.savefig(HERE / "fig_steady_flow.png",dpi=200,bbox_inches="tight"); plt.close(fig)
d2,x2,y2,z2=load("f_still.npz"); yc=(y2[1:]+y2[:-1])/2; j=abs(yc+12).argmin()
fig,ax=plt.subplots(figsize=(7.4,3.2)); m=side(ax,d2,x2,z2,j,float(np.ceil(d2["sp"].max()*20)/20)); ax.set_xlim(-50,60); ax.set_ylim(-18,41); fig.colorbar(m,ax=ax,label="air speed (m/s)",shrink=.75,pad=.02)
fig.savefig(HERE / "fig_steady_still.png",dpi=200,bbox_inches="tight"); plt.close(fig)
# board top temperature, 2m/s LVEL
zc=(z[1:]+z[:-1])/2; k=np.nonzero(zc<1.5545)[0].max(); T=np.ma.masked_where(d["fluid"][k]|d["blocked"][k],d["T"][k])
fig,ax=plt.subplots(figsize=(5.2,4.4)); m=ax.pcolormesh(x,y,T,cmap="Oranges",rasterized=True); ax.set_xlim(-25,25); ax.set_ylim(-23,23); ax.set_aspect("equal"); fig.colorbar(m,ax=ax,label="°C",shrink=.85,pad=.03)
for n,a in (("Q2",(.5,-16.3,5.1,6.1)),("Q1",(.5,-9.1,5.1,6.2)),("L4",(-12.8,-16.3,10.9,10.3)),("U1",(11.8,-13.6,3.5,4.5))):
    ax.add_patch(Rectangle(a[:2],a[2],a[3],fill=False,ec="#1d2330",lw=1.2)); ax.text(a[0]+a[2]/2,a[1]+a[3]+.6,n,ha="center",va="bottom",fontsize=11,weight="bold") if n!="Q2" else ax.text(a[0]+a[2]/2,a[1]-.5,n,ha="center",va="top",fontsize=11,weight="bold")
ax.set_xlabel("mm, air from the left"); fig.savefig(HERE / "fig_steady_board.png",dpi=200,bbox_inches="tight")
