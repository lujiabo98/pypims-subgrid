"""Portable saved-snapshot Carlisle evaluation with explicit hashed references.
显式指定带哈希参照，按冻结保存时刻评价 Carlisle；观测单列。
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from .carlisle import digest


def raster(path):
    with Path(path).open() as stream:
        header={}
        for _ in range(6):
            key,value=stream.readline().split();header[key.lower()]=float(value)
        array=np.loadtxt(stream).reshape(int(header['nrows']),int(header['ncols']))
    array[array==header['nodata_value']]=np.nan
    return array,header


def metric(ref,pred,mask):
    """Frozen common-domain metrics. / 冻结共同域指标，偏差为 SG−HF。"""
    m=mask & np.isfinite(ref)&np.isfinite(pred);a=ref[m];b=pred[m]
    wet=(a>.03)|(b>.03);rw=a>.03
    if not len(a):
        raise ValueError('Empty evaluation domain')
    return dict(rmse_all_m=float(np.sqrt(np.mean((a-b)**2))),
                rmse_union_m=float(np.sqrt(np.mean((a[wet]-b[wet])**2))) if wet.any() else 0.,
                rmse_hf_wet_m=float(np.sqrt(np.mean((a[rw]-b[rw])**2))) if rw.any() else 0.,
                bias_sg_minus_hf_m=float(np.mean(b[rw]-a[rw])) if rw.any() else 0.,
                csi=float(np.sum((a>.03)&(b>.03))/max(np.sum(wet),1)),cells=int(m.sum()))


def initial_depth(z,h,ratio):
    """Preserve coarse initial volume while resolving fine terrain.
    在细地形上重构初始深度，并保持粗格初始体积。
    """
    nr,nc=z.shape[0]//ratio,z.shape[1]//ratio
    blocks=z.reshape(nr,ratio,nc,ratio).transpose(0,2,1,3).reshape(nr*nc,ratio*ratio)
    equiv=np.repeat(h[:nr,:nc].reshape(-1,1),ratio*ratio,axis=1)
    valid=np.isfinite(blocks);order=np.argsort(np.where(valid,blocks,np.inf),axis=1)
    zz=np.take_along_axis(blocks,order,axis=1);hh=np.take_along_axis(equiv,order,axis=1)
    vv=np.isfinite(zz);zs=np.where(vv,zz,0);hs=np.where(vv,hh,0)
    count=vv.sum(1);k=np.arange(1,blocks.shape[1]+1)[None,:];cumz=np.cumsum(zs,1)
    candidate=(cumz+hs.sum(1)[:,None])/k
    upper=np.concatenate([zz[:,1:],np.full((len(blocks),1),np.inf)],axis=1)
    upper=np.where(np.isfinite(upper),upper,np.inf)
    ok=(candidate<=upper+1e-12)&(k<=count[:,None]);idx=ok.argmax(1)
    eta=candidate[np.arange(len(blocks)),idx]
    eta=np.where(hs.sum(1)==0,np.nanmin(blocks,1),eta)
    depth=np.where(valid,np.maximum(eta[:,None]-blocks,0),np.nan)
    return depth.reshape(nr,nc,ratio,ratio).transpose(0,2,1,3).reshape(z.shape)


def _reference(manifest_path):
    manifest_path=Path(manifest_path).resolve();data=json.loads(manifest_path.read_text())
    def file(row):
        path=Path(row['path']);path=path if path.is_absolute() else manifest_path.parent/path
        if digest(path)!=row['sha256']:
            raise ValueError('Reference checksum mismatch: '+str(path))
        return path.resolve()
    return data,file


def evaluate(runs_index,reference_manifest,output,observations_manifest=None,language='both',font_zh=None):
    """Evaluate four complete events with frozen metrics, no historical cache.
    按冻结指标评价四档完整事件，不依赖历史缓存。
    """
    runs_index=Path(runs_index).resolve();rows=json.loads(runs_index.read_text())
    if sorted(r['dx'] for r in rows)!=[25,50,100,200]:
        raise ValueError('All four complete resolutions are required')
    cases={r['dx']:Path(r['case']) for r in rows}
    for row in rows:
        if row['exit_code'] or row['time_s']!=245700:
            raise ValueError('Incomplete run')
        residual=row.get('relative_mass_residual',abs(row['mass_residual_m3'])/max(row['boundary_in_m3']+row['rain_m3'],1.))
        clipping=row.get('clipping_m3',row.get('actual_sources',{}).get('clipping_m3',0))
        if not np.isfinite(residual) or residual<0 or residual>1e-4 or clipping!=0:
            raise ValueError('Run mass gate failed')
    ref,file=_reference(reference_manifest)
    times=list(range(0,245701,900))
    frame_rows=ref['hf_frames'];frame_times=[r['time_s'] for r in frame_rows]
    # Validate original timestamps before integer conversion or duplicate-key collapse.
    # 在整数转换或字典覆盖重复键之前，校验原始时间戳。
    if (len(frame_rows)!=len(times) or
            any(isinstance(t,bool) or not isinstance(t,(int,float)) or not np.isfinite(t)
                for t in frame_times) or sorted(frame_times)!=times):
        raise ValueError('HF reference must have the frozen 274 frames')
    frames={int(r['time_s']):file(r) for r in frame_rows}
    dem,header=raster(file(ref['dem']));z=dem[:600,:920];mask=np.isfinite(z)
    if z.shape!=(600,920) or header['cellsize']!=5:
        raise ValueError('Expected original 5 m DEM and frozen common domain')
    points=pd.read_csv(file(ref['points']))
    if len(points)!=18 or points.Name.duplicated().any():
        raise ValueError('Expected exactly 18 original point IDs')
    rr=((header['yllcorner']+header['nrows']*5-points.Y.values)/5).astype(int)
    cc=((points.X.values-header['xllcorner'])/5).astype(int)
    if not ((rr>=0)&(rr<600)&(cc>=0)&(cc<920)).all():
        raise ValueError('Validation point outside the frozen common domain')
    out=Path(output).resolve();out.mkdir(parents=True,exist_ok=False)
    maxima={dx:np.zeros_like(z) for dx in (5,25,50,100,200)}
    dynamics=[];series=[]
    for t in times:
        hf,_=raster(frames[t]);hf=hf[:600,:920];maxima[5]=np.maximum(maxima[5],hf)
        current={5:hf}
        for dx,case in sorted(cases.items()):
            if t==0:
                h,_=raster(case/'output/h_0.asc');sg=initial_depth(z,h,dx//5)
            else:
                eta,_=raster(case/'output'/('eta_%d.asc'%t))
                sg=np.maximum(np.repeat(np.repeat(eta,dx//5,0),dx//5,1)[:600,:920]-z,0.)
            maxima[dx]=np.maximum(maxima[dx],sg);current[dx]=sg
            m=metric(hf,sg,mask);m.update(dx=dx,time_s=t,hf_volume_common_m3=float(np.nansum(hf)*25),sg_reconstructed_volume_common_m3=float(np.nansum(sg)*25));dynamics.append(m)
        for dx,a in current.items():
            for j,name in enumerate(points.Name):
                series.append(dict(dx=dx,time_s=t,point=name,depth_m=float(a[rr[j],cc[j]])))
    maximum=[]
    for dx in sorted(cases):
        m=metric(maxima[5],maxima[dx],mask);m.update(dx=dx,coarsening=dx//5);maximum.append(m)
    dynamic=pd.DataFrame(dynamics);hydrographs=pd.DataFrame(series);peaks=[]
    for (dx,name),group in hydrographs.groupby(['dx','point']):
        at=group.depth_m.idxmax();peaks.append(dict(dx=int(dx),point=name,peak_depth_m=float(group.loc[at,'depth_m']),peak_time_s=int(group.loc[at,'time_s'])))
    (out/'maximum_metrics.json').write_text(json.dumps(maximum,indent=2)+'\n')
    dynamic.to_csv(out/'dynamic_metrics.csv',index=False);hydrographs.to_csv(out/'point_hydrographs.csv',index=False)
    pd.DataFrame(peaks).to_csv(out/'point_peaks.csv',index=False)
    summary=pd.DataFrame(maximum).merge(dynamic.groupby('dx')[['rmse_union_m','csi']].mean().rename(columns={'rmse_union_m':'mean_dynamic_rmse_union_m','csi':'mean_dynamic_csi'}),on='dx')
    summary.to_csv(out/'summary.csv',index=False)
    np.savez_compressed(str(out/'maxima.npz'),DEM=z,**{'HF' if dx==5 else 'SG_%d'%dx:a for dx,a in maxima.items()})
    protocol=dict(passed=True,runs_index_sha256=digest(runs_index),reference_manifest_sha256=digest(Path(reference_manifest)),
                  wet_threshold_m=.03,bias='SG-HF, HF-wet pixels',common_shape=[600,920],
                  maxima='274 saved snapshots; native step maxima separate',initial='volume-conserving fine reconstruction',
                  observations='skipped: no observations manifest' if observations_manifest is None else 'separate conditional comparison')
    if observations_manifest:
        _observations(observations_manifest,cases,frames,dem,out)
    _figures(maxima,hydrographs,list(points.Name)[:3],out,language,font_zh)
    protocol['figure_sha256']={p.name:digest(p) for p in out.glob('*.png')}
    protocol['data_sha256']={p.name:digest(p) for p in out.iterdir() if p.suffix in ('.csv','.npz','.json')}
    (out/'evaluation_protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    return protocol


def _observation_window(obs,time_zero,offset):
    """Select the inclusive physical window before converting time to float seconds.
    先按整数纳秒筛选包含两端的物理时间窗，再转成浮点秒。
    """
    delta=(pd.to_datetime(obs.dateTime)-pd.Timestamp(time_zero)).to_numpy(dtype='timedelta64[ns]')
    ns=delta.astype(np.int64)
    value=obs.value.to_numpy(dtype=float)+offset
    # Older pandas may multiply by 1e-9 and round the valid endpoint above 245700.
    # 旧 pandas 的 1e-9 缩放可能把合法终点舍入到 245700 以上，不能用它筛选样本。
    keep=(ns>=900_000_000_000)&(ns<=245_700_000_000_000)&np.isfinite(value)&(obs.quality.values=='Good')
    return ns[keep].astype(np.float64)/1_000_000_000.,value[keep]


def _observations(manifest,cases,frames,dem,out):
    """Observed stage uses explicit legacy datum assumptions, never HF labels.
    观测水位显式记录历史高程假设，与 HF 比较分别报告。
    """
    ref,file=_reference(manifest);stations=pd.read_csv(file(ref['stations']))
    offsets={'Sheepmount':6.934,'Botcherby Bridge':12.612,'Denton Holme':13.326}
    if ref['datum_offsets_m']!=offsets or ref['time_zero']!='2005-01-07 00:00:00':
        raise ValueError('Frozen observation datum/time assumptions differ')
    records=[];metrics=[]
    for _,station in stations.iterrows():
        name=station['name'];obs=pd.read_csv(file(ref['series'][name]))
        sec,val=_observation_window(obs,ref['time_zero'],offsets[name])
        if not len(sec):
            raise ValueError('No qualified observations for '+name)
        for dx in (5,25,50,100,200):
            ts=[];sim=[]
            for t in range(900,245701,900):
                path=frames[t] if dx==5 else cases[dx]/'output'/('eta_%d.asc'%t)
                a,h=raster(path);r=int((h['yllcorner']+h['nrows']*dx-station.Y)/dx);c=int((station.X-h['xllcorner'])/dx)
                if r<0 or c<0 or r>=a.shape[0] or c>=a.shape[1]:
                    raise ValueError('Observation station outside case')
                level=a[r,c]+(dem[r,c] if dx==5 else 0);ts.append(t);sim.append(level)
            y=np.interp(sec,ts,sim);d=y-val
            metrics.append(dict(station=name,dx=dx,n=len(d),rmse_stage_m=float(np.sqrt(np.mean(d*d))),bias_sim_minus_obs_m=float(np.mean(d)),peak_sim_m=float(max(sim)),peak_obs_m=float(max(val)),datum_offset_m=offsets[name],status='conditional_on_legacy_datum_offsets'))
            records.extend(dict(station=name,dx=dx,time_s=float(t),observed_absolute_level_m=float(a),simulated_level_m=float(b)) for t,a,b in zip(sec,val,y))
    (out/'observation_metrics.json').write_text(json.dumps(metrics,indent=2)+'\n')
    pd.DataFrame(records).to_csv(out/'observation_hydrographs.csv',index=False)
    (out/'observation_provenance.json').write_text(json.dumps(ref,indent=2)+'\n')


def _figures(maxima,series,names,out,language,font_zh):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    languages=['en','zh-CN'] if language=='both' else [language]
    chinese=None
    if 'zh-CN' in languages:
        if font_zh:
            font_manager.fontManager.addfont(font_zh);chinese=font_manager.FontProperties(fname=font_zh).get_name()
        else:
            fonts={f.name for f in font_manager.fontManager.ttflist}
            chinese=next((n for n in ['Microsoft YaHei','SimHei','Noto Sans CJK SC','WenQuanYi Zen Hei'] if n in fonts),None)
        if not chinese:
            raise RuntimeError('Chinese figures require a local CJK font; use --font-zh')
    for lang in languages:
        zh=lang=='zh-CN'
        with plt.rc_context({'font.family':chinese if zh else 'DejaVu Sans','axes.unicode_minus':False}):
            extent=[0,4.6,0,3.0];top=max(float(np.nanmax(a)) for a in maxima.values())
            fig,axes=plt.subplots(1,5,figsize=(17,3.7),constrained_layout=True)
            for ax,dx in zip(axes,(5,25,50,100,200)):
                a=maxima[dx];im=ax.imshow(np.where(a>.03,a,np.nan),extent=extent,origin='upper',vmin=0,vmax=top,cmap='Blues')
                ax.set_title('HF 5 m' if dx==5 else 'SG %d m (%d×)'%(dx,dx//5));ax.set_xlabel('相对东向距离 / km' if zh else 'Relative easting / km')
            axes[0].set_ylabel('相对北向距离 / km' if zh else 'Relative northing / km');fig.colorbar(im,ax=axes,label='最大水深 / m' if zh else 'Maximum depth / m',shrink=.8)
            fig.savefig(out/('maximum_depth.'+lang+'.png'),dpi=180);plt.close(fig)
            # Compare wet support at the same threshold and fixed physical mask.
            # 在相同湿阈值和固定物理掩膜下比较淹没范围。
            from matplotlib.colors import ListedColormap
            from matplotlib.patches import Patch
            colors=['white','#d95f02','#1b9e77','#7570b3']
            fig,axes=plt.subplots(1,4,figsize=(14,3.7),constrained_layout=True)
            for ax,dx in zip(axes,(25,50,100,200)):
                valid=np.isfinite(maxima[5])&np.isfinite(maxima[dx])
                categories=(maxima[5]>.03).astype(float)+2*(maxima[dx]>.03)
                ax.imshow(np.where(valid,categories,np.nan),extent=extent,origin='upper',vmin=0,vmax=3,cmap=ListedColormap(colors))
                ax.set_title('SG %d m'%dx);ax.set_xlabel('相对东向距离 / km' if zh else 'Relative easting / km')
            axes[0].set_ylabel('相对北向距离 / km' if zh else 'Relative northing / km')
            labels=['仅 HF','仅 SG','HF 与 SG 共同'] if zh else ['HF only','SG only','HF and SG']
            fig.legend(handles=[Patch(facecolor=c,label=l) for c,l in zip(colors[1:],labels)],loc='lower center',bbox_to_anchor=(.5,-.08),ncol=3)
            fig.savefig(out/('wet_extent.'+lang+'.png'),dpi=180,bbox_inches='tight');plt.close(fig)
            fig,axes=plt.subplots(1,4,figsize=(14,3.7),constrained_layout=True)
            for ax,dx in zip(axes,(25,50,100,200)):
                im=ax.imshow(maxima[dx]-maxima[5],extent=extent,origin='upper',vmin=-3,vmax=3,cmap='RdBu_r');ax.set_title('SG %d m − HF'%dx)
                ax.set_xlabel('相对东向距离 / km' if zh else 'Relative easting / km')
            axes[0].set_ylabel('相对北向距离 / km' if zh else 'Relative northing / km');fig.colorbar(im,ax=axes,label='水深差 / m' if zh else 'Depth difference / m',extend='both',shrink=.8)
            fig.savefig(out/('depth_error.'+lang+'.png'),dpi=180);plt.close(fig)
            fig,axes=plt.subplots(1,3,figsize=(13,3.6),constrained_layout=True)
            for ax,name in zip(axes,names):
                for dx in (5,25,50,100,200):
                    g=series[(series.point==name)&(series.dx==dx)];ax.plot(g.time_s/3600,g.depth_m,label='HF 5 m' if dx==5 else 'SG %d m'%dx)
                ax.set_title(str(name));ax.set_xlabel('时间 / h' if zh else 'Time / h');ax.set_ylabel('水深 / m' if zh else 'Depth / m')
            axes[-1].legend(fontsize=8);fig.savefig(out/('hydrographs.'+lang+'.png'),dpi=180);plt.close(fig)
