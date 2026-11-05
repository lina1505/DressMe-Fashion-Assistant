import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import CropEditor from '../components/CropEditor';
import { useAuth } from '../contexts/AuthContext';
import { imageObjectUrl } from '../services/api';
import { fetchWardrobe, analyzeCrop, discardDraft, confirmDraft, deleteWardrobeItem,
  itemDisplayPath, draftDisplayPath, displayCategory, itemSlot, pretty, closeCategoryChoices, changeWardrobeCategory, useOriginalWardrobeImage } from '../services/wardrobe';
import './ClosetPage.css';
import './ClosetIntegration.css';

const backgrounds = import.meta.glob('../assets/dressing2.{png,jpg,jpeg,webp}', { eager:true, query:'?url', import:'default' });
const dressingBackground = Object.values(backgrounds)[0] || '';
const CATEGORIES = ['All','Tops','Bottoms','Dresses','Outerwear','Shoes','Bags','Accessories','Other'];
const ICONS = {All:'▦',Tops:'♧',Bottoms:'▥',Dresses:'♢',Outerwear:'♧',Shoes:'⌁',Bags:'▢',Accessories:'◎',Other:'✧'};
import OutfitGenerator from '../components/OutfitGenerator';
import WardrobeCleanup from '../components/WardrobeCleanup';
import WardrobeGaps from '../components/WardrobeGaps';
import DiscoveryUiPolish from '../components/DiscoveryUiPolish';
import '../components/DiscoveryUiPolish.css';
const ACTIONS = [
  {id:'outfit',icon:'✧',title:'Generate outfit',sub:'Looks from your own Closet',stamp:'STYLE FILE',tone:'yellow'},
  {id:'cleanup',icon:'⟲',title:'Wardrobe cleanup',sub:'Spot similar pieces',stamp:'CLEAN UP',tone:'cream'},
  {id:'gaps',icon:'◇',title:'Find gaps',sub:'Discover missing combinations',stamp:'GAP FINDER',tone:'pink'},
  {id:'tryon',icon:'◎',title:'My Mirror',sub:'Try your Closet pieces on',stamp:'MIRROR MODE',tone:'blue'},
  {id:'looks',icon:'♡',title:'My Looks',sub:'Saved outfits & wear diary',stamp:'MY LOOKBOOK',tone:'blue'},
];
// Individual clothing likes have been removed: only saved outfits have favorites.
const labelCategory = item => ['jacket','coat','blazer'].includes((item.category||'').toLowerCase()) ? 'Outerwear' : displayCategory(item);
const friendlyError = error => typeof error?.message === 'string' ? error.message : 'Something went wrong. Please try again.';

export default function ClosetPage({onBack}) {
  const navigate=useNavigate();
  const { user, signOut }=useAuth();
  const [logoutBusy,setLogoutBusy]=useState(false);
  const location=useLocation();
  const [items,setItems]=useState([]);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const [railY,setRailY]=useState(null);
  const [entering,setEntering]=useState(()=>sessionStorage.getItem('dm-closet-enter')==='1');
  const [category,setCategory]=useState('All');
  const [search,setSearch]=useState('');
  const [activePanel,setActivePanel]=useState(null);
  const [profileOpen,setProfileOpen]=useState(false);
  const [leavingForMirror,setLeavingForMirror]=useState(false);
  const mirrorNavTimer=useRef(null);
  const [selectedId,setSelectedId]=useState(null);
  const [slide,setSlide]=useState(0);
  const [autoPlay,setAutoPlay]=useState(true);

  const [flow,setFlow]=useState(''); // choose, crop, preview
  const [uploadKind,setUploadKind]=useState(null); // clothing / shoes / accessory; shoes uses accessory model internally
  const [sourceFile,setSourceFile]=useState(null);
  const [draft,setDraft]=useState(null);
  const [previewUrl,setPreviewUrl]=useState('');
  const [busy,setBusy]=useState(false);
  const [flowError,setFlowError]=useState('');
  const [suggestedKind,setSuggestedKind]=useState(null);
  const [lastCrop,setLastCrop]=useState(null);
  const [cropUrl,setCropUrl]=useState('');
  const [preferOriginal,setPreferOriginal]=useState(false);
  const [categoryChoice,setCategoryChoice]=useState(null);
  const [editingCategory,setEditingCategory]=useState(false);
  const fileRef=useRef(null);
  const urls=useRef([]);
  const mounted=useRef(true);
  const selected=items.find(item=>item.id===selectedId)||null;
  const previewChoices=closeCategoryChoices(draft?.analysis);
  const savedChoices=closeCategoryChoices(selected?.record);

  const refresh=async()=>{
    setLoading(true);setError('');
    try {
      const rows=await fetchWardrobe();
      const withImages=await Promise.all(rows.map(async item=>{
        let image='';
        try { image=await imageObjectUrl(itemDisplayPath(item.item_id)); urls.current.push(image); } catch { /* no thumbnail */ }
        return {id:item.item_id, name:pretty(item.category),category:labelCategory(item),image,record:item};
      }));
      if(mounted.current) setItems(withImages);
    } catch(e) {if(mounted.current) setError(friendlyError(e));}
    finally {if(mounted.current) setLoading(false);}
  };
  useEffect(()=>{mounted.current=true;refresh();return()=>{mounted.current=false; urls.current.forEach(u=>URL.revokeObjectURL(u));};},[]);

  useEffect(()=>{if(!dressingBackground)return; const photo=new Image();let active=true;
    const measure=()=>{if(!active||!photo.naturalWidth)return;const w=window.innerWidth,h=window.innerHeight;const scale=Math.max(w/photo.naturalWidth,h/photo.naturalHeight);setRailY((h-photo.naturalHeight*scale)/2+photo.naturalHeight*.338*scale)};
    photo.onload=measure;photo.src=dressingBackground;if(photo.complete)measure();window.addEventListener('resize',measure);
    return()=>{active=false;window.removeEventListener('resize',measure)};
  },[]);
  useEffect(()=>setSlide(0),[category,search]);
  useEffect(()=>{if(!entering)return;sessionStorage.removeItem('dm-closet-enter');const t=setTimeout(()=>setEntering(false),1250);return()=>clearTimeout(t)},[entering]);
  useEffect(()=>()=>{if(mirrorNavTimer.current)window.clearTimeout(mirrorNavTimer.current)},[]);
  useEffect(()=>{if(location.state?.openProfile){setActivePanel('profile');navigate(location.pathname,{replace:true,state:null})}},[location.state?.openProfile]);
  const filtered=useMemo(()=>items.filter(item=>(category==='All'||item.category===category)&&item.name.toLowerCase().includes(search.toLowerCase().trim())),[items,category,search]);
  const visible=useMemo(()=>!filtered.length?[]:Array.from({length:Math.min(5,filtered.length)},(_,i)=>filtered[((slide+i)%filtered.length+filtered.length)%filtered.length]),[filtered,slide]);
  useEffect(()=>{if(!autoPlay||filtered.length<=5||activePanel||selected||flow)return;const timer=setInterval(()=>setSlide(n=>n+1),4300);return()=>clearInterval(timer)},[autoPlay,filtered.length,activePanel,selected,flow]);
  useEffect(()=>{const escape=e=>{if(e.key==='Escape'&&!busy){setActivePanel(null);setSelectedId(null);setProfileOpen(false)}};window.addEventListener('keydown',escape);return()=>window.removeEventListener('keydown',escape)},[busy]);
  const startAdd=()=>{setFlow('choose');setSelectedId(null);setActivePanel(null);setFlowError('');setSourceFile(null);setUploadKind(null);setDraft(null);setSuggestedKind(null);setLastCrop(null);setCategoryChoice(null);setPreferOriginal(false);if(cropUrl){URL.revokeObjectURL(cropUrl);setCropUrl('')}};
  const chooseKind=kind=>{setUploadKind(kind);fileRef.current?.click()};
  const fileSelected=e=>{const file=e.target.files?.[0];e.target.value='';if(!file)return;if(!['image/jpeg','image/png','image/webp'].includes(file.type)){setFlowError('Use a JPG, PNG or WebP photo.');return;}setSourceFile(file);setFlowError('');setSuggestedKind(null);setLastCrop(null);setFlow('crop')};
  const analyze=async (crop, requestedKind=uploadKind)=>{
    setBusy(true);setFlowError('');setSuggestedKind(null);setLastCrop(crop);setCategoryChoice(null);setPreferOriginal(false);
    if(cropUrl)URL.revokeObjectURL(cropUrl);
    setCropUrl(URL.createObjectURL(crop));
    try {
      if(draft?.draft_id)await discardDraft(draft.draft_id).catch(()=>{});
      if(previewUrl){URL.revokeObjectURL(previewUrl);setPreviewUrl('');}
      const data=await analyzeCrop(crop,requestedKind);
      setUploadKind(requestedKind);
      setDraft(data);
      try {setPreviewUrl(await imageObjectUrl(draftDisplayPath(data.draft_id)));}
      catch{setFlowError('The preview could not be loaded; you can retry your crop.');}
      setFlow('preview');
    } catch(e){setFlowError(friendlyError(e));setSuggestedKind(e.suggestedKind || null);}
    finally{setBusy(false)};
  };
  const recrop=async()=>{
    if(previewUrl){URL.revokeObjectURL(previewUrl);setPreviewUrl('')}
    if(draft?.draft_id)await discardDraft(draft.draft_id).catch(()=>{});
    setDraft(null);setFlow('crop');setFlowError('');setSuggestedKind(null);setCategoryChoice(null);setPreferOriginal(false);
  };
  const cancelFlow=async()=>{
    if(busy)return;
    if(previewUrl)URL.revokeObjectURL(previewUrl);
    if(draft?.draft_id)await discardDraft(draft.draft_id).catch(()=>{});
    setPreviewUrl('');if(cropUrl){URL.revokeObjectURL(cropUrl);setCropUrl('');}setFlow('');setSourceFile(null);setDraft(null);setFlowError('');setSuggestedKind(null);setLastCrop(null);setCategoryChoice(null);setPreferOriginal(false);
  };
  const save=async()=>{
    if(!draft?.draft_id)return;setBusy(true);setFlowError('');
    try {
      await confirmDraft(draft.draft_id,{categoryChoice: categoryChoice, useOriginal: preferOriginal});
      if(previewUrl)URL.revokeObjectURL(previewUrl);
      if(cropUrl){URL.revokeObjectURL(cropUrl);setCropUrl('');}
      setPreviewUrl('');setDraft(null);setFlow('');setSourceFile(null);setLastCrop(null);setCategoryChoice(null);setPreferOriginal(false);
      setCategory('All');setSearch('');setSlide(0);
      await refresh();
    }catch(e){setFlowError(friendlyError(e));}finally{setBusy(false)};
  };
  const updateSavedCategory=async choice=>{
    if(!selected || editingCategory)return;
    setEditingCategory(true);setError('');
    try {await changeWardrobeCategory(selected.id,choice);await refresh();}
    catch(e){setError(friendlyError(e));}finally{setEditingCategory(false)};
  };
  const keepSavedOriginal=async()=>{
    if(!selected || editingCategory)return;
    setEditingCategory(true);setError('');
    try {await useOriginalWardrobeImage(selected.id);await refresh();}
    catch(e){setError(friendlyError(e));}finally{setEditingCategory(false)};
  };
  const remove=async id=>{
    if(!window.confirm('Remove this piece from My Closet?'))return;
    try {await deleteWardrobeItem(id);setSelectedId(null);await refresh();}
    catch(e){setError(friendlyError(e))}
  };

  const back=()=>onBack?onBack():navigate('/');
  const logout=async()=>{setLogoutBusy(true);setError('');try{await signOut();navigate('/login',{replace:true})}catch(e){setError(friendlyError(e))}finally{setLogoutBusy(false)}};
  const goMirror=(selectedItemId=null)=>{
    if(mirrorNavTimer.current || leavingForMirror)return;
    const state={fromCloset:true,...(selectedItemId?{selectedItemId}:{})};
    // Accessibility: no transition when the user asks for reduced motion.
    if(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches){navigate('/mirror',{state});return;}
    setSelectedId(null);setActivePanel(null);setProfileOpen(false);
    setLeavingForMirror(true);
    mirrorNavTimer.current=window.setTimeout(()=>navigate('/mirror',{state}),500);
  };
  const openAction=id=>{if(id==='tryon')goMirror();else if(id==='looks')navigate('/looks');else setActivePanel(id)};
  const activeAction=ACTIONS.find(a=>a.id===activePanel);
  const attr=selected?.record?.attributes || {};
  return <div className="dm-closet" style={{'--closet-background':dressingBackground?`url("${dressingBackground}")`:'none','--photo-rail-y':railY===null?'35vh':`${railY}px`}}>
    <div className="dm-closet-backdrop" aria-hidden="true"/>{entering&&<div className="dm-closet-entry-curtain" aria-hidden="true"/>}
    {leavingForMirror&&<div className="dm-closet-mirror-exit" aria-hidden="true">
      <span className="dm-closet-mirror-exit-ray" />
      <span className="dm-closet-mirror-exit-star star-a">✦</span>
      <span className="dm-closet-mirror-exit-star star-b">✧</span>
      <span className="dm-closet-mirror-exit-star star-c">✦</span>
      <span className="dm-closet-mirror-exit-label">a little mirror magic ♡</span>
    </div>}
    <header className="dm-closet-navbar"><button className="dm-closet-logo" onClick={back} aria-label="DressMe home">Dress<span>Me</span><sup>✦</sup></button><div className="dm-closet-navright"><button className="dm-closet-back" onClick={back}>← <span>Back home</span></button><div className="dm-closet-profile-wrap"><button className="dm-closet-profile" onClick={()=>setProfileOpen(v=>!v)}><span className="dm-closet-avatar">{user?.name?.slice(0,1)?.toUpperCase()||'♡'}</span><span className="dm-profile-text">{user?.name||'My profile'}</span><span>⌄</span></button>{profileOpen&&<div className="dm-closet-profile-menu"><small>{user?.email || `${items.length} pieces in your closet`}</small><button onClick={()=>{setProfileOpen(false);navigate('/looks')}}>♡ My Looks</button><button onClick={()=>{setProfileOpen(false);navigate('/profile')}}>View profile</button><button onClick={back}>Back to home</button><button disabled={logoutBusy} onClick={logout}>Log out</button></div>}</div></div></header>
    <main className="dm-closet-content">
      <section className="dm-closet-intro" aria-label="My Closet navigation">
        <div className="dm-closet-topline">
          <div className="dm-closet-heading-group">
            <div className="dm-closet-eyebrow">✦ THE MAIN CHARACTER'S WARDROBE ✦</div>
            <h1>My <em>Closet</em><span className="dm-closet-heading-star">✳</span></h1>
            <p>YOUR PIECES. YOUR STYLE. <span>YOUR RULES.</span></p>
          </div>
          <nav className="dm-closet-mini-wardrobe" aria-label="Closet filters and add item">
            <div className="dm-closet-mini-counter" aria-live="polite" aria-label={`${filtered.length} matching pieces out of ${items.length}`}>
              <strong>{String(filtered.length).padStart(2, '0')}</strong>
              <span>{category === 'All' ? 'pieces' : `of ${items.length}`}</span>
            </div>
            <div className="dm-closet-mini-cabinet">
              <div className="dm-closet-categories" role="group" aria-label="Filter your saved pieces">
                {CATEGORIES.map(cat=><button key={cat} type="button" className={category===cat?'active':''} onClick={()=>setCategory(cat)} aria-pressed={category===cat}><span aria-hidden="true">{ICONS[cat]}</span>{cat}</button>)}
              </div>
            </div>
            <button type="button" className="dm-add-hero dm-mini-add" onClick={startAdd} aria-label="Add a new piece to My Closet">＋ Add to Closet <span>♡</span></button>
          </nav>
        </div>
      </section>
      <nav className="dm-closet-actions" aria-label="DressMe features">{ACTIONS.map((action,i)=><button key={action.id} type="button" className={`dm-closet-action dm-closet-action-${action.tone}`} style={{'--tilt':`${i%2?2.3:-2.5}deg`,'--order':i}} onClick={()=>openAction(action.id)}><span className="dm-closet-action-tape" aria-hidden="true"/><span className="dm-closet-action-photo"><span className="dm-closet-action-icon">{action.icon}</span><span className="dm-closet-action-stamp">{action.stamp}</span></span><span className="dm-closet-action-text"><strong>{action.title}</strong><small>{action.sub}</small></span><span className="dm-closet-action-arrow" aria-hidden="true">↗</span></button>)}</nav>
      <section className="dm-polaroid-rack" aria-label="Your wardrobe collection">{filtered.length>5&&<button className="dm-closet-carousel-nav prev" onClick={()=>{setSlide(n=>n-1);setAutoPlay(false)}} aria-label="Previous pieces">‹</button>}
        <div className="dm-polaroid-cards">{visible.map((item,index)=><article key={item.id} className="dm-polaroid dm-closet-garment" style={{'--card-index':index}}><span className="dm-polaroid-string" aria-hidden="true"/><span className="dm-polaroid-clip" aria-hidden="true"/><button className="dm-closet-garment-view" onClick={()=>setSelectedId(item.id)} aria-label={`View ${item.name}`}>{item.image?<img src={item.image} alt={item.name}/>:<span className="dm-image-missing">♡ Image unavailable</span>}</button><div className="dm-closet-garment-caption"><strong title={item.name}>{item.name}</strong><span>{item.category}</span></div></article>)}
          {visible.length===0&&<div className="dm-closet-no-results"><span>✧</span><strong>{items.length?'No pieces found':'Your Closet is waiting ♡'}</strong><small>{items.length?'Try another filter.':'Add your first piece with the yellow button above.'}</small>{items.length>0&&<button onClick={()=>{setCategory('All');setSearch('')}}>Show all ↗</button>}</div>}
        </div>{filtered.length>5&&<button className="dm-closet-carousel-nav next" onClick={()=>{setSlide(n=>n+1);setAutoPlay(false)}} aria-label="Next pieces">›</button>}</section>
      {loading&&<div className="dm-closet-toast">Loading your closet… ♡</div>}{error&&<div className="dm-closet-toast error" role="alert">{error} <button onClick={refresh}>Retry</button></div>}
    </main>
    <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={fileSelected}/>
    {activePanel==='outfit'&&!selected&&!flow&&<div className="dm-discovery-host dm-discovery-host-outfit">
      <DiscoveryUiPolish mode="outfit"/>
      <OutfitGenerator onClose={()=>setActivePanel(null)} onOpenGaps={()=>setActivePanel('gaps')} />
    </div>}
    {activePanel==='cleanup'&&!selected&&!flow&&<WardrobeCleanup items={items} onClose={()=>setActivePanel(null)} />}
    {activePanel==='gaps'&&!selected&&!flow&&<div className="dm-discovery-host dm-discovery-host-gaps">
      <DiscoveryUiPolish mode="gaps"/>
      <WardrobeGaps items={items} onClose={()=>setActivePanel(null)} />
    </div>}
    {(flow||selected||(activePanel&&!['outfit','cleanup','gaps'].includes(activePanel)))&&<div className="dm-closet-modal-scrim dm-modal-overlay" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy){if(flow)cancelFlow();else{setSelectedId(null);setActivePanel(null)}}}}><section className="dm-closet-modal dm-flow-modal" role="dialog" aria-modal="true" aria-label={flow?'Add to Closet':selected?'Piece details':activeAction?.title||'Profile'}><button className="dm-closet-modal-close" onClick={()=>flow?cancelFlow():(setSelectedId(null),setActivePanel(null))} disabled={busy} aria-label="Close">×</button>
      {flow==='choose'&&<div className="dm-uploader-body"><span className="dm-closet-eyebrow">STEP 01 / NEW DROP</span><h2>What's the new find? ♡</h2><p className="dm-flow-tip">Pick a collection, then upload a clear photo. We'll recognize the exact type for you.</p><div className="dm-kind-options"><button onClick={()=>chooseKind('clothing')}><span>♧</span><strong>Clothing</strong><small>Tops, bottoms, dresses, jackets</small></button><button onClick={()=>chooseKind('shoes')}><span>⌁</span><strong>Shoes</strong><small>Sneakers, boots, sandals</small></button><button onClick={()=>chooseKind('accessory')}><span>✧</span><strong>Accessories</strong><small>Bags, hats, glasses, jewelry</small></button></div></div>}
      {flow==='crop'&&<CropEditor file={sourceFile} onBack={()=>setFlow('choose')} busy={busy} onSubmit={analyze}/>}
      {flow==='preview'&&<div className="dm-uploader-body dm-compact-preview"><span className="dm-closet-eyebrow">STEP 03 / THE BIG REVEAL</span><h2>Keep this piece? ♡</h2><p className="dm-flow-tip">AI suggests <strong>{pretty(categoryChoice || draft?.analysis?.category)}</strong></p>
        <div className="dm-flow-preview"><div className="dm-flow-checker">{(preferOriginal?cropUrl:previewUrl)&&<img src={preferOriginal?cropUrl:previewUrl} alt="Preview of your piece"/>}</div>
        <div className="dm-preview-note" role="status">{preferOriginal?'♡ Original photo selected':draft?.segmentation?.status==='cutout'?'✦ Clean cutout ready!':draft?.segmentation?.reason==='footwear_preview_original'?'♡ Already clear — original kept.':draft?.segmentation?.reason==='segmentation_not_supported'?'♡ Looks good as it is — original kept.':'♡ Cutout skipped — original kept.'}</div></div>
        {draft?.segmentation?.status==='cutout'&&<button type="button" className="dm-subtle-link dm-photo-switch" onClick={()=>setPreferOriginal(v=>!v)}>{preferOriginal?'↩ Show cutout':'Prefer the original photo?'}</button>}
        {previewChoices.length>0&&<div className="dm-tie-picker"><span className="dm-tie-caption">✧ Very close AI guesses — which fits best?</span><div className="dm-tie-options" role="group" aria-label="Choose the most accurate category">{previewChoices.map(v=><button type="button" key={v.category} className={(categoryChoice||draft?.analysis?.category)===v.category?'chosen':''} aria-pressed={(categoryChoice||draft?.analysis?.category)===v.category} onClick={()=>setCategoryChoice(v.category)}>{pretty(v.label)}</button>)}</div></div>}
        <div className="dm-flow-mini-tags"><span>{pretty(draft?.analysis?.attributes?.primary_color||'Color unknown')}</span><span>AI suggestion</span></div>
        <div className="dm-flow-buttons"><button disabled={busy} onClick={recrop}>↶ Re-crop</button><button disabled={busy||!previewUrl} className="dm-flow-primary" onClick={save}>{busy?'Saving…':'♡ Add to Closet'}</button></div></div>}
      {flowError&&<div className="dm-flow-alert" role="alert"><p className="dm-flow-error">{flowError}</p>{suggestedKind&&lastCrop&&<button type="button" className="dm-switch-kind" disabled={busy} onClick={()=>analyze(lastCrop,suggestedKind)}>↻ Switch to {suggestedKind==='shoes'?'Shoes':suggestedKind==='accessory'?'Accessories':'Clothing'} and retry</button>}</div>}
      {selected&&!flow&&<div className="dm-detail-card"><div className="dm-closet-modal-photo">{selected.image&&<img src={selected.image} alt={selected.name}/>}</div><button type="button" className="dm-subtle-link dm-original-link" disabled={editingCategory} onClick={keepSavedOriginal}>♡ Keep original photo</button><span className="dm-closet-eyebrow">DRESSME STYLE FILE / {selected.category.toUpperCase()}</span><h2>{selected.name} <span>♡</span></h2><p className="dm-detail-caption">{pretty(selected.record?.family)} · AI suggestion</p><div className="dm-detail-tags">{[['Color',attr.primary_color],['Style',(attr.style_tags||[]).join(' · ')],['Pattern',attr.pattern],['Season',attr.season],['Sleeve',attr.sleeve_length]].filter(([,v])=>v).map(([k,v])=><div key={k}><small>{k}</small><strong>{pretty(v)}</strong></div>)}</div>
        {savedChoices.length>0&&<div className="dm-tie-picker"><span className="dm-tie-caption">✧ Very close AI guesses — pick the right one</span><div className="dm-tie-options" role="group" aria-label="Correct this ambiguous item">{savedChoices.map(v=><button type="button" key={v.category} disabled={editingCategory} className={selected.record.category===v.category?'chosen':''} aria-pressed={selected.record.category===v.category} onClick={()=>updateSavedCategory(v.category)}>{pretty(v.label)}</button>)}</div></div>}
        <div className="dm-closet-modal-buttons"><button disabled={!itemSlot(selected.record)} title={!itemSlot(selected.record)?'This category is not supported by My Mirror yet.':undefined} onClick={()=>{setSelectedId(null);goMirror(selected.id)}}>✦ Try in My Mirror</button><button onClick={()=>remove(selected.id)}>Remove item</button></div>{!itemSlot(selected.record)&&<span className="dm-tiny-info">My Mirror doesn't support this type yet.</span>}</div>}
      {activePanel&&!selected&&!flow&&<><div className="dm-closet-modal-spark">✦</div><span className="dm-closet-eyebrow">DRESSME / COMING NEXT</span><h2>{activeAction?.title||'My profile'}</h2><p>{activePanel==='outfit'?'The outfit recommendation feature is not connected yet. My Mirror is ready for choosing your own looks.':activePanel==='gaps'?'Your wardrobe gaps will appear here when the recommendation module is integrated.':`Account: ${user?.name || 'DressMe'} (${user?.email || 'unknown'}) · Style quiz handled by your teammate.`}</p><button className="dm-closet-modal-primary" onClick={()=>{setActivePanel(null);goMirror()}}>Explore My Mirror ↗</button></>}
    </section></div>}
  </div>;
}
