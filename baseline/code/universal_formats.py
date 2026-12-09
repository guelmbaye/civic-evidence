"""Optional local OCR and GeoTIFF capabilities. Explicit opt-in via environment.
No external services, no remote datasets, no auxiliary sidecar files.
"""
import os,re,subprocess,io,json,shutil
from pathlib import Path
from importlib.metadata import version
from gate0 import sha
from extended_evidence import MAX_FILE,MAX_PASSAGES,spans

MAX_OCR_PAGES=4
MAX_PIXELS=2_000_000

def enabled(name):return os.environ.get('CIVIC_ENABLE_'+name,'0')=='1'

def ocr_config():
    exe=os.environ.get('CIVIC_TESSERACT') or shutil.which('tesseract')
    folder=os.environ.get('CIVIC_TESSDATA')
    if not exe or not folder:raise ValueError('Set CIVIC_TESSERACT and CIVIC_TESSDATA (eng.traineddata directory)')
    exe=Path(exe).resolve();folder=Path(folder).resolve();data=folder/'eng.traineddata'
    if not exe.is_file() or not data.is_file():raise ValueError('OCR executable/language data not found')
    return exe,folder

def fingerprint():
    cfg={'ocr':enabled('OCR'),'raster':enabled('RASTER')}
    if cfg['ocr']:
        exe,folder=ocr_config();cfg.update(ocr_packages={n:version(n) for n in ('pypdfium2','Pillow')},tesseract_sha256=sha(exe),eng_sha256=sha(folder/'eng.traineddata'),tesseract_version=subprocess.run([str(exe),'--version'],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=5,check=True).stdout.splitlines()[0])
    if cfg['raster']:
        import rasterio
        cfg.update(raster_packages={n:version(n) for n in ('rasterio','numpy')},gdal=rasterio.__gdal_version__)
    return cfg

def ocr_pdf(reg,sid):
    if not enabled('OCR'):return [],'ocr_disabled'
    from pypdf import PdfReader
    import pypdfium2 as pdfium
    _,p=reg.resolve(sid)
    if p.suffix.lower()!='.pdf' or p.stat().st_size>MAX_FILE:return [],'ocr_file_limit'
    # OCR only on pages without native text; do not substitute OCR for readable text.
    raw=p.read_bytes();reader=PdfReader(io.BytesIO(raw),strict=True)
    if reader.is_encrypted or len(reader.pages)>150:return [],'ocr_pdf_limit'
    blank=[i for i,page in enumerate(reader.pages) if not (page.extract_text() or '').strip()]
    if not blank:return [],'ocr_not_needed'
    if len(blank)>MAX_OCR_PAGES:return [],'ocr_page_limit'
    exe,folder=ocr_config();out=[];doc=pdfium.PdfDocument(raw)
    try:
        for i in blank:
            page=doc[i]
            try:
                w,h=page.get_size();scale=min(150/72,(MAX_PIXELS/(w*h))**.5)
                bmp=page.render(scale=scale)
                try:
                    im=bmp.to_pil();buf=io.BytesIO();im.save(buf,format='PNG');im.close()
                finally:bmp.close()
            finally:page.close()
            proc=subprocess.run([str(exe),'stdin','stdout','--tessdata-dir',str(folder),'-l','eng','--psm','6'],input=buf.getvalue(),capture_output=True,timeout=12,check=True)
            for n,line in enumerate(proc.stdout.decode('utf-8',errors='strict').splitlines(),1):
                for j,s in enumerate(spans(line),1):
                    if len(out)>=MAX_PASSAGES:return [],'ocr_passage_limit'
                    out.append(reg.evidence(sid,f'page={i+1}; OCR-derived line={n}; span={j}; Tesseract eng; review transcription',s).to_dict())
    finally:doc.close()
    return out,'ocr_extracted_requires_review' if out else 'ocr_no_text'

def raster_lookup(reg,q):
    if not enabled('RASTER') or len(reg.records)!=1 or q['Context'].strip().lower() not in ('','use stored numeric values.'):return None
    sid=next(iter(reg.records));_,p=reg.resolve(sid)
    if p.suffix.lower() not in ('.tif','.tiff'):return None
    text=q['Question'].strip().lower().rstrip('? .')
    patterns={r'what is the (?:raster |image )?width in pixels':'width',r'what is the (?:raster |image )?height in pixels':'height',r'how many bands (?:does the raster have|are there)':'bands',r'what is the (?:raster )?(?:coordinate reference system|crs)':'crs'}
    kind=next((v for k,v in patterns.items() if re.fullmatch(k,text)),None)
    m=re.fullmatch(r'what is the (minimum|maximum|average) (?:raw |stored )?pixel value of band (\d{1,3})',text)
    if not kind and not m:return None
    base={'status':'UNRESOLVED','answer':None,'model_calls':0,'generated_tokens':0,'method':'raster_native'}
    if p.stat().st_size>MAX_FILE:return {**base,'reason':'file_size_limit'}
    import rasterio,numpy as np
    try:
        # MemoryFile disallows implicit local sidecar access; only verified GeoTIFF bytes.
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_PAM_ENABLED='NO'):
            with rasterio.MemoryFile(p.read_bytes()) as mf, mf.open() as ds:
                if ds.driver!='GTiff':raise ValueError('Not native GeoTIFF')
                if kind:
                    if kind=='width':answer=f'{ds.width} pixels'
                    elif kind=='height':answer=f'{ds.height} pixels'
                    elif kind=='bands':answer=f'{ds.count} '+('band' if ds.count==1 else 'bands')
                    else:
                        if not ds.crs:raise ValueError('CRS absent')
                        code=ds.crs.to_authority()
                        if not code:raise ValueError('CRS authority not uniquely identified')
                        answer=':'.join(code)
                    loc='GeoTIFF metadata; '+kind; detail=kind+': '+answer
                else:
                    op,band=m[1],int(m[2]);
                    if ds.width*ds.height>MAX_PIXELS or not 1<=band<=ds.count:raise ValueError('Band/pixel scan limit')
                    if np.dtype(ds.dtypes[band-1]).kind not in 'iuf':raise ValueError('Unsupported pixel type')
                    if q['Context'].strip().lower()!='use stored numeric values.' and (ds.scales[band-1]!=1 or ds.offsets[band-1]!=0):raise ValueError('Scaled pixels require explicit stored mode')
                    pixels=ds.read(band,masked=True).compressed()
                    if not len(pixels) or not np.isfinite(pixels).all():raise ValueError('No valid finite pixels')
                    val={'minimum':np.min,'maximum':np.max,'average':lambda a:np.mean(a,dtype=np.float64)}[op](pixels)
                    if op=='average':answer=format(float(val),'.6f').rstrip('0').rstrip('.')
                    else:answer=str(val.item())
                    loc=f'GeoTIFF band={band}; full raster; mask/nodata excluded; stored values; {op}; valid_pixels={len(pixels)}'
                    detail=f'{op}: {answer}; {len(pixels)} valid stored pixels of {ds.width*ds.height}; scale={ds.scales[band-1]}; offset={ds.offsets[band-1]}'
        return {**base,'status':'CANDIDATE_REQUIRES_REVIEW','answer':answer,'evidence':reg.evidence(sid,loc,detail).to_dict(),'reason':'native_metadata_or_bounded_statistic'}
    except (ValueError,OSError,rasterio.errors.RasterioError) as e:return {**base,'reason':str(e)}
