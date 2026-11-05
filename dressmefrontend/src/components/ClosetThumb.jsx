// Thumbnail of a piece from the user's closet. Shared by the Should I Buy page and Cher's chat cards.
// The image is fetched with the session cookie (itemImageUrl), so it only works for the signed-in user's own pieces.
import { useEffect, useState } from 'react';
import { itemImageUrl } from '../api/dressmeApi';
import './ClosetThumb.css';

export default function ClosetThumb({ itemId, className = '', alt = 'A piece from your closet' }) {
  const [src, setSrc] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    setSrc(null); setFailed(false);
    itemImageUrl(itemId).then(url => alive && setSrc(url)).catch(() => alive && setFailed(true));
    return () => { alive = false; };
  }, [itemId]);
  if (failed) return <div className={`dm-thumb dm-thumb-missing ${className}`}>?</div>;
  return src
    ? <img className={`dm-thumb ${className}`} src={src} alt={alt} />
    : <div className={`dm-thumb dm-shimmer ${className}`} />;
}
