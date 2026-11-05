import { useEffect, useRef, useState } from 'react';

// What is visible inside the fixed crop frame is exactly what is uploaded.
export default function CropEditor({ file, onBack, onSubmit, busy }) {
  const frame = useRef(null);
  const imgRef = useRef(null);
  const pointer = useRef(null);
  const [src, setSrc] = useState('');
  const [natural, setNatural] = useState({ w: 1, h: 1 });
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [error, setError] = useState('');
  const [dimensions, setDimensions] = useState({w: 360, h: 430});
  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setSrc(url); setZoom(1); setPan({x:0,y:0}); setError('');
    return () => URL.revokeObjectURL(url);
  }, [file]);
  useEffect(() => {
    if (!frame.current || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([e]) => setDimensions({w:e.contentRect.width,h:e.contentRect.height}));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);
  const baseScale = Math.max(dimensions.w / natural.w, dimensions.h / natural.h);
  const drawW = natural.w * baseScale * zoom;
  const drawH = natural.h * baseScale * zoom;
  const maxX = Math.max(0,(drawW-dimensions.w)/2);
  const maxY = Math.max(0,(drawH-dimensions.h)/2);
  const clamped = {x:Math.max(-maxX,Math.min(maxX,pan.x)), y:Math.max(-maxY,Math.min(maxY,pan.y))};
  const move = e => {
    if (!pointer.current) return;
    setPan({x: Math.max(-maxX,Math.min(maxX,pointer.current.x + e.clientX-pointer.current.px)),
      y: Math.max(-maxY,Math.min(maxY,pointer.current.y + e.clientY-pointer.current.py))});
  };
  const exportCrop = async () => {
    if (!imgRef.current?.complete || !natural.w) return;
    setError('');
    try {
      const size = Math.min(1024,Math.round(800 / dimensions.w * dimensions.h));
      const width = 800, height = size;
      const canvas = document.createElement('canvas'); canvas.width=width;canvas.height=height;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle='#ffffff';ctx.fillRect(0,0,width,height);
      ctx.drawImage(imgRef.current, ((dimensions.w-drawW)/2+clamped.x)*width/dimensions.w,
        ((dimensions.h-drawH)/2+clamped.y)*height/dimensions.h,
        drawW*width/dimensions.w, drawH*height/dimensions.h);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', .94));
      if (!blob) throw new Error('Could not prepare your photo.');
      await onSubmit(new File([blob], 'dressme-crop.jpg', {type:'image/jpeg'}));
    } catch (exc) { setError(exc.message); }
  };
  return <div className="dm-uploader-body">
    <span className="dm-closet-eyebrow">STEP 02 / PICK YOUR PIECE</span>
    <h2>Make it the star ✦</h2>
    <p className="dm-flow-tip">Drag to frame your piece, then zoom if needed. <strong>Keep one item in focus</strong> (a pair of shoes counts as one). Worn or laid flat — both work!</p>
    <div ref={frame} className="dm-crop-frame" onPointerDown={e=>{ if (busy) return; pointer.current={px:e.clientX,py:e.clientY,x:clamped.x,y:clamped.y}; e.currentTarget.setPointerCapture(e.pointerId); }} onPointerMove={move} onPointerUp={()=>{pointer.current=null;}} onPointerCancel={()=>{pointer.current=null;}}>
      {src && <img ref={imgRef} src={src} alt="Crop your uploaded item" draggable={false} onLoad={e=>setNatural({w:e.currentTarget.naturalWidth,h:e.currentTarget.naturalHeight})}
        style={{width:drawW,height:drawH,left:(dimensions.w-drawW)/2+clamped.x,top:(dimensions.h-drawH)/2+clamped.y}} />}
      <span className="dm-crop-corner tl"/><span className="dm-crop-corner tr"/><span className="dm-crop-corner bl"/><span className="dm-crop-corner br"/>
    </div>
    <label className="dm-crop-zoom">ZOOM <input aria-label="Photo zoom" type="range" min="1" max="3" step="0.02" value={zoom} onChange={e=>setZoom(Number(e.target.value))} disabled={busy}/><span>{Math.round(zoom*100)}%</span></label>
    {error && <p className="dm-flow-error" role="alert">{error}</p>}
    <div className="dm-flow-buttons"><button type="button" onClick={onBack} disabled={busy}>← Back</button><button className="dm-flow-primary" onClick={exportCrop} disabled={busy}>{busy?'Your AI stylist is working…':'✦ Preview my piece'}</button></div>
  </div>;
}
