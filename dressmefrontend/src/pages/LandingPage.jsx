import { useEffect, useRef, useState } from "react";
import { gsap } from "gsap";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import "./LandingPage.css";
import "./LandingAccountMenu.css";
import landing from "../assets/landing.png";
import miroir from "../assets/miroir.png";

import duo from "../assets/duo.png";
import girl from "../assets/girl.png";
import boy from "../assets/boy.png";
import clothes from "../assets/clothes.png";
import clothes3 from "../assets/clothes3.jpg";
import dressing from "../assets/dressing.png";
import les2 from "../assets/les2.png";
import khomsa from "../assets/khomsa.png";
import tel from "../assets/tel.png";

// Routes already used by the DressMe frontend. No new page/API is invented.
const FEATURE_DESTINATIONS = {
  wardrobe: "/closet",
  outfits: "/closet",
  tryon: "/mirror",
  buy: "/should-i-buy",
  chatbot: "/chat-with-cher",
};

const features = [
  {
    id: "wardrobe",
    number: "01",
    tone: "pink",
    icon: "♧",
    title: "AI Wardrobe",
    text: "Upload your clothes, organize your closet and see what’s missing.",
    visual: "wardrobe",
    cta: "OPEN MY WARDROBE",
  },
  {
    id: "outfits",
    number: "02",
    tone: "yellow",
    icon: "✦",
    title: "Smart Outfits",
    text: "Turn what you own into outfits for class, café, date night or whatever’s next.",
    visual: "boy",
    cta: "BUILD MY LOOK",
  },
  {
    id: "tryon",
    number: "03",
    tone: "lilac",
    icon: "♡",
    title: "Virtual Try-On",
    text: "See the look on you before wearing it out.",
    visual: "tryon",
    cta: "TRY IT ON",
  },
  {
    id: "buy",
    number: "04",
    tone: "peach",
    icon: "?",
    title: "Should I Buy This?",
    text: "Cute… but does your closet actually need it?",
    visual: "buy",
    cta: "CHECK BEFORE I BUY",
  },
  {
    id: "chatbot",
    number: "05",
    tone: "blue",
    icon: "⌁",
    title: "Smart Chatbot",
    text: "Your personal AI stylist. Ask about your closet, your plans or local finds.",
    visual: "chat",
    cta: "ASK DRESSME",
  },
];

function FeatureVisual({ type }) {
  if (type === "wardrobe") {
    return (
      <div className="feature-visual wardrobe-visual">
        <img src={dressing} alt="Digital wardrobe clothes" />
        <span className="visual-note">↳ Missing something?</span>
      </div>
    );
  }

  if (type === "boy") {
    return (
      <div className="feature-visual outfit-visual">
        <span className="mini-sticker">AI PICK ✦</span>
        <img src={girl} alt="Smart outfit inspiration" />
      </div>
    );
  }

  if (type === "tryon") {
    return (
      <div className="feature-visual tryon-visual">
        <div className="tryon-photo tryon-person">
          <img src={clothes3} alt="Virtual try-on model" />
        </div>
        <span className="tryon-arrow">→</span>
        <div className="tryon-photo tryon-clothes">
          <img src={les2} alt="Wardrobe pieces" />
        </div>
      </div>
    );
  }

  if (type === "buy") {
    return (
      <div className="feature-visual buy-visual">
        <img src={boy} alt="Wardrobe pieces being evaluated" />
        <ul>
          <li>Matches my style?</li>
          <li>Already own it?</li>
          <li>Fits my budget?</li>
          <li>Responsible choice?</li>
        </ul>
      </div>
    );
  }

  return (
    <div className="feature-visual chat-visual">
      <div className="chat-bubble chat-user">Wedding in Sousse. What do I wear?</div>
      <div className="chat-bubble chat-ai">I found 3 looks from your closet ✦</div>
    </div>
  );
}

function BackgroundMotifs({ variant }) {
  return (
    <div className={`motifs motifs-${variant}`} aria-hidden="true">
      <img src={khomsa} alt="" className="motif motif-k1" />
      <img src={tel} alt="" className="motif motif-t1" />
      <img src={khomsa} alt="" className="motif motif-k2" />
      <img src={tel} alt="" className="motif motif-t2" />
      <span className="motif motif-star">✦</span>
      <span className="motif motif-heart">♡</span>
      <span className="motif motif-wave">〰</span>
    </div>
  );
}

export default function LandingPage() {
  const navigate = useNavigate();
  const { user, signOut } = useAuth();
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [profileModalOpen, setProfileModalOpen] = useState(false);
  const [signoutBusy, setSignoutBusy] = useState(false);
  const [accountError, setAccountError] = useState('');
  const accountMenuRef = useRef(null);
  const [mirrorOpening, setMirrorOpening] = useState(false);
  const sceneRef = useRef(null);
  const artworkRef = useRef(null);
  const veilRef = useRef(null);
  const khomsaRef = useRef(null);
  const progressRef = useRef(null);
  const loadingRef = useRef(null);
  const beamRef = useRef(null);
  const afternoonRef = useRef(null);
  const timelineRef = useRef(null);
  const authVeilRef = useRef(null);
  const [authLeaving, setAuthLeaving] = useState(false);

  useEffect(() => {
    if (!accountMenuOpen) return undefined;
    const outside = (event) => {
      if (accountMenuRef.current && !accountMenuRef.current.contains(event.target)) {
        setAccountMenuOpen(false);
      }
    };
    const escape = (event) => {
      if (event.key === 'Escape') setAccountMenuOpen(false);
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [accountMenuOpen]);

  useEffect(() => {
    if (!profileModalOpen) return undefined;
    const escape = (event) => {
      if (event.key === 'Escape') setProfileModalOpen(false);
    };
    document.addEventListener('keydown', escape);
    return () => document.removeEventListener('keydown', escape);
  }, [profileModalOpen]);

  const logoutFromHome = async () => {
    if (signoutBusy) return;
    setSignoutBusy(true);
    setAccountError('');
    try {
      await signOut();
      setAccountMenuOpen(false);
      setProfileModalOpen(false);
      navigate('/login', { replace: true });
    } catch (error) {
      setAccountError(error.message || 'Unable to log out. Please try again.');
    } finally {
      setSignoutBusy(false);
    }
  };

  useEffect(() => {
    if (sessionStorage.getItem("dressme-auth-return") !== "1") return;
    sessionStorage.removeItem("dressme-auth-return");
    const veil = authVeilRef.current;
    if (!veil) return;
    gsap.fromTo(veil, { autoAlpha: 1 }, {
      autoAlpha: 0, duration: 1.15, ease: "sine.inOut"
    });
  }, []);

  const goToAuth = (event, target) => {
    event.preventDefault();
    if (authLeaving || mirrorOpening) return;
    setAuthLeaving(true);
    const veil = authVeilRef.current;
    gsap.fromTo(veil, { autoAlpha: 0 }, {
      autoAlpha: 1, duration: .85, ease: "sine.inOut",
      onComplete: () => navigate(target)
    });
  };

  const openCloset = (event) => {
    event.preventDefault();
    if (mirrorOpening) return;
    setMirrorOpening(true);

    requestAnimationFrame(() => requestAnimationFrame(() => {
      const scene = sceneRef.current;
      const art = artworkRef.current;
      const veil = veilRef.current;
      const hand = khomsaRef.current;
      const progress = progressRef.current;
      const loading = loadingRef.current;
      const beam = beamRef.current;
      const afternoon = afternoonRef.current;
      if (![scene, art, veil, hand, progress, loading, beam, afternoon].every(Boolean)) {
        setMirrorOpening(false);
        return;
      }
      timelineRef.current?.kill();
       gsap.set(scene, { autoAlpha: 0 });
       gsap.set(art, { scale: 1, xPercent: -50, yPercent: -50, filter: "brightness(.9) blur(0px)" });
       gsap.set(veil, { opacity: .1 });
       gsap.set(hand, { autoAlpha: 0, scale: .7, y: 12, rotation: -8 });
       gsap.set(progress, { scaleX: 0, transformOrigin: "left center" });
       gsap.set(loading, { autoAlpha: 0, y: 18 });
       gsap.set(beam, { autoAlpha: 0, xPercent: -130 });
       gsap.set(afternoon, { autoAlpha: 0, scale: 1.035, filter: "brightness(1.15)" });

       // 1. Zoom into the mirror; 2. khomsa loading; 3. warm afternoon crossfade.
       const tl = gsap.timeline({ defaults: { ease: "power2.inOut" } });
       timelineRef.current = tl;
       tl.to(scene, { autoAlpha: 1, duration: .28 }, 0)
         .to(art, { scale: 1.48, filter: "brightness(1.06) blur(1px)", duration: 2.15, ease: "power3.inOut" }, .12)
         .to(veil, { opacity: .19, duration: 1.1 }, .8)
         .to(loading, { autoAlpha: 1, y: 0, duration: .5 }, 2.05)
         .to(hand, { autoAlpha: 1, scale: 1, y: 0, rotation: 0, duration: .6 }, 2.2)
         .to(progress, { scaleX: .36, duration: .9, ease: "power1.inOut" }, 2.45)
         .to(hand, { y: -8, scale: 1.06, duration: .68, repeat: 2, yoyo: true, ease: "sine.inOut" }, 2.65)
         .to(progress, { scaleX: 1, duration: 1.55, ease: "power1.inOut" }, 3.4)
         .to(afternoon, { autoAlpha: 1, scale: 1, filter: "brightness(1)", duration: 1.65, ease: "sine.inOut" }, 4.65)
         .to(beam, { autoAlpha: .85, xPercent: 175, duration: 1.45, ease: "sine.inOut" }, 4.7)
         .to(loading, { autoAlpha: 0, y: -10, duration: .52 }, 4.7)
         .to(hand, { autoAlpha: 0, duration: .35 }, 4.75)
         .to(veil, { opacity: 0, duration: .8 }, 4.7)
         .call(() => {
           sessionStorage.setItem("dm-closet-enter", "1");
           navigate("/closet");
           timelineRef.current = null;
         }, [], 6.12);
    }));
  };

  return (
    <main className="dressme">
      <section className="hero" id="home">
        <header className="site-header dm-editorial-header">
          <nav className="main-nav dm-nav-left" aria-label="Explore DressMe">
            <a href="#features">Features</a>
            <a href="#how">About us</a>
          </nav>
          <nav className="main-nav dm-nav-right" aria-label="Account">
            {user ? <>
              <a href="/looks" onClick={event => {event.preventDefault();navigate('/looks')}}>My Looks ♡</a>
              <div className="dm-home-account-wrap" ref={accountMenuRef}>
                <button type="button" className="dm-home-account-trigger"
                  aria-haspopup="menu" aria-expanded={accountMenuOpen}
                  aria-controls="dm-home-account-menu"
                  onClick={() => { setAccountError(''); setAccountMenuOpen(open => !open); }}>
                  {user.name} <span className="dm-home-account-chevron" aria-hidden="true">⌄</span>
                </button>
                {accountMenuOpen && <div className="dm-home-account-menu" id="dm-home-account-menu" role="menu">
                  <div className="dm-home-account-person">
                    <span className="dm-home-account-avatar" aria-hidden="true">{user.name?.slice(0,1)?.toUpperCase() || '♡'}</span>
                    <div><strong>{user.name}</strong><small title={user.email}>{user.email}</small></div>
                  </div>
                  <button type="button" role="menuitem" onClick={() => {setAccountMenuOpen(false);navigate('/profile');}}>
                    <span aria-hidden="true">♙</span> My Profile <span aria-hidden="true">↗</span>
                  </button>
                  <button type="button" role="menuitem" disabled={signoutBusy} onClick={logoutFromHome}>
                    <span aria-hidden="true">↪</span> {signoutBusy ? 'Logging out…' : 'Log out'}
                  </button>
                  {accountError && <p role="alert" className="dm-home-account-error">{accountError}</p>}
                </div>}
              </div>
            </> : <>
              <a href="/login" onClick={(event) => goToAuth(event, "/login")}>Log in</a>
              <a className="dm-nav-signup" href="/signup" onClick={(event) => goToAuth(event, "/signup")}>Sign me up ↗</a>
            </>}
          </nav>
        </header>
        <div className="dm-floating-slogans" aria-hidden="true">
          <span>AS IF!</span><span>Totally iconic!</span><span>Ugh, whatever!</span><span>Outfit crisis?</span>
          <span>Main character energy!</span><span>Whatever, I’m fabulous.</span>
          <span>Oops! ♡</span><span>Fashion emergency!</span><span>So fetch ✦</span>
          <span>Pick me a look!</span><span>Obsessed ♡</span><span>Like, totally!</span>
          <span>✧</span><span>♡</span><span>✦</span><span>☆</span>
        </div>
        <div className="dm-ambient-decor" aria-hidden="true">
          <span className="dm-ambient-symbol dm-ambient-star">✧</span>
          <span className="dm-ambient-symbol dm-ambient-star">✦</span>
          <span className="dm-ambient-symbol dm-ambient-star">☆</span>
          <span className="dm-ambient-symbol dm-ambient-star">✧</span>
          <img className="dm-ambient-khomsa" src={khomsa} alt="" />
          <img className="dm-ambient-khomsa" src={khomsa} alt="" />
          {Array.from({ length: 14 }, (_, i) => <i className={`dm-light-speck dm-light-speck-${i + 1}`} key={i} />)}
        </div>
        <div className="hero-copy">
          <a className="brand dm-hero-brand" href="#home" aria-label="DressMe home">Dress<span>Me</span><sup>✦</sup></a>
          <span className="hero-kicker">YOUR DIGITAL CLOSET, OBVIOUSLY ✦</span>

          <h1>
            <span>Your closet says</span>
            <span>a lot about</span>
            <em>you.</em>
          </h1>

          <div className="hero-editorial-index">01 / YOUR CLOSET</div>
            <p>
            DressMe is the AI stylist for the closet you already own.
            Build outfits for every plan, skip the bad buys, and find the
            missing piece in Tunisia.
          </p>

          <div className="hero-actions">
            <a className="button button-pink button-large dm-hero-primary" href="/closet" onClick={openCloset}>
              <span>Open my closet</span><b>→</b>
            </a>
            <a className="secondary-link" href="#features">
              See what it does <b>↓</b>
            </a>
          </div>

          
        </div>

        <div className="dm-hero-photo" aria-hidden="true">
          <img src={landing} alt="" className="dm-hero-photo-img" />
        </div>
      </section>

      <section className="features" id="features">
        <div className="section-title">
          <div>
            <span>pick your crisis ↓</span>
            <h2>So… what can <em>DressMe</em> do?</h2>
          </div>
          <p>Five tools. One closet. Better decisions.</p>
        </div>

        <div className="feature-grid">
          {features.map((feature) => (
            <article className={`feature-card tone-${feature.tone}`} id={feature.id} key={feature.id}>
              <div className="feature-meta">
                <span className="feature-icon">{feature.icon}</span>
                <span className="feature-number">{feature.number}</span>
              </div>

              <h3>{feature.title}</h3>
              <p className="feature-copy">{feature.text}</p>

              <FeatureVisual type={feature.visual} />

              {feature.id === "wardrobe" && (
                <div className="feature-info">
                  <b>Find your gaps.</b>
                  <span>See where to fill them in Tunisia. ↗</span>
                </div>
              )}

              {feature.id === "buy" && (
                <span className="micro-label">BUDGET · REDUNDANCY · RESPONSIBLE BUYING</span>
              )}

              <a
                className="feature-button"
                href={FEATURE_DESTINATIONS[feature.id]}
                onClick={(event) => {
                  event.preventDefault();
                  if (feature.id === "outfits") {
                    // ClosetPage consumes this state to open the EXISTING OutfitGenerator modal.
                    navigate("/closet", { state: { openPanel: "outfit" } });
                  } else if (feature.id === 'buy') {
                    // Should I Buy This? page: verdict from /api/purchase/should-i-buy.
                    navigate('/should-i-buy');
                  } else {
                    navigate(FEATURE_DESTINATIONS[feature.id]);
                  }
                }}
              >
                <span>{feature.cta}</span><b>↗</b>
              </a>
            </article>
          ))}
        </div>
      </section>

      <section className="how" id="how">
        <BackgroundMotifs variant="brown" />

        <div className="how-content">
          <figure className="closet-photo">
            <i className="tape tape-pink" />
            <img src={dressing} alt="A full wardrobe" />
            <figcaption>It all starts in your closet.</figcaption>
          </figure>

          <div className="how-text">
            <span className="script-intro">DressMe gets to know</span>
            <h2>Your closet.<br /><em>Your rules.</em></h2>

            <div className="steps">
              <div className="step">
                <b>01</b>
                <div>
                  <strong>Upload what you own.</strong>
                  <span>Your wardrobe becomes digital.</span>
                </div>
              </div>
              <div className="step">
                <b>02</b>
                <div>
                  <strong>Tell us the plan.</strong>
                  <span>Occasion, mood, place and context.</span>
                </div>
              </div>
              <div className="step">
                <b>03</b>
                <div>
                  <strong>Get your look.</strong>
                  <span>Wear what you own and fill only real gaps.</span>
                </div>
              </div>
            </div>
          </div>

          <aside className="local-card">
            <span>LOCAL MODE / TN</span>
            <img src={khomsa} alt="" aria-hidden="true" />
            <h3>Find it in<br />Tunisia.</h3>
            <p>Spot the gap.<br />Find the piece.<br />Know where to get it.</p>
            <hr />
            <small>TUNIS · SOUSSE · SFAX · + MORE</small>
            <a href="#features">EXPLORE LOCAL ↗</a>
          </aside>
        </div>
      </section>

      <section className="impact">
        <BackgroundMotifs variant="cream" />

        <div className="impact-heading">
          <span>Style smarter. Choose better. ♡</span>
          <h2>DressMe supports the<br /><em>Sustainable Development Goals.</em></h2>
        </div>

        <div className="impact-grid">
          <article className="impact-item">
            <b>12</b>
            <div>
              <small>USE MORE. WASTE LESS.</small>
              <h3>Responsible Consumption and Production</h3>
              <p>Reduce redundant purchases, make better use of your wardrobe and support more responsible buying decisions.</p>
            </div>
          </article>

          <article className="impact-item">
            <b>09</b>
            <div>
              <small>FASHION + TECHNOLOGY</small>
              <h3>Industry, Innovation and Infrastructure</h3>
              <p>Use AI, computer vision and intelligent recommendation systems to create innovative fashion services.</p>
            </div>
          </article>

          <article className="impact-item">
            <b>08</b>
            <div>
              <small>THINK LOCAL.</small>
              <h3>Decent Work and Economic Growth</h3>
              <p>Highlight Tunisian shops and local fashion businesses through location-aware recommendations.</p>
            </div>
          </article>
        </div>

        <p className="impact-signature">
          Clothes you own. Choices that make sense. <b>♡ DressMe</b>
        </p>
      </section>

      {profileModalOpen && user && <div className="dm-home-profile-backdrop"
        onMouseDown={event => { if (event.target === event.currentTarget) setProfileModalOpen(false); }}>
        <section className="dm-home-profile-dialog" role="dialog" aria-modal="true" aria-labelledby="dm-home-profile-title">
          <button type="button" className="dm-home-profile-close" aria-label="Close profile"
            onClick={() => setProfileModalOpen(false)}>×</button>
          <span className="dm-home-profile-eyebrow">DRESSME / MY SPACE ✦</span>
          <h2 id="dm-home-profile-title">My <em>Profile</em> ♡</h2>
          <span className="dm-home-profile-avatar" aria-hidden="true">{user.name?.slice(0,1)?.toUpperCase() || '♡'}</span>
          <dl>
            <div><dt>Name</dt><dd>{user.name}</dd></div>
            <div><dt>Email</dt><dd>{user.email}</dd></div>
          </dl>
          <p>Your account, your wardrobe, your saved looks.</p>
          <div className="dm-home-profile-actions">
            <button type="button" onClick={() => {setProfileModalOpen(false);navigate('/closet');}}>My Closet ↗</button>
            <button type="button" onClick={() => {setProfileModalOpen(false);navigate('/looks');}}>My Looks ♡</button>
          </div>
        </section>
      </div>}
      <div ref={authVeilRef} className="dm-auth-transition-veil" aria-hidden="true" />
      {mirrorOpening && (
        <div ref={sceneRef} className="dm-cinema-scene" role="status" aria-live="polite" aria-label="Opening your digital closet">
          <div className="dm-cinema-art" ref={artworkRef}>
            <img src={miroir} alt="Retro 90s dressing mirror with polaroids and a softly blurred wardrobe" />
          </div>
          <div className="dm-cinema-afternoon" ref={afternoonRef} aria-hidden="true" />
          <div className="dm-cinema-veil" ref={veilRef} />
          <div className="dm-cinema-light" ref={beamRef} />
          <div className="dm-cinema-grain" aria-hidden="true" />
          <div className="dm-cinema-ui">
            <div className="dm-cinema-topline">
              <span>DressMe / 1995 EDITION</span>
              <span>YOUR SPACE, YOUR STYLE ✦</span>
            </div>
            <div className="dm-cinema-loader" ref={loadingRef}>
              <img ref={khomsaRef} src={khomsa} alt="" className="dm-cinema-khomsa" />
              <div className="dm-cinema-loader-label">
                <span>OPENING YOUR CLOSET</span>
                <span className="dm-cinema-dots">...</span>
              </div>
              <div className="dm-cinema-track"><div ref={progressRef} className="dm-cinema-fill" /></div>

            </div>
            <div className="dm-cinema-footer">
              <span>NO DRESS CODE. JUST YOUR STYLE.</span>
              <span>♡ SAME CLOSET. MORE POSSIBILITIES.</span>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
