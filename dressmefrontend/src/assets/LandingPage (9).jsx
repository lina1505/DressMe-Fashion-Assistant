import "./LandingPage.css";

import duo from "../assets/duo.png";
import girl from "../assets/girl.png";
import boy from "../assets/boy.png";
import clothes from "../assets/clothes.png";
import clothes3 from "../assets/clothes3.jpg";
import dressing from "../assets/dressing.png";
import les2 from "../assets/les2.png";
import khomsa from "../assets/khomsa.png";
import tel from "../assets/tel.png";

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
        <img src={clothes} alt="Digital wardrobe clothes" />
        <span className="visual-note">↳ Missing something?</span>
      </div>
    );
  }

  if (type === "boy") {
    return (
      <div className="feature-visual outfit-visual">
        <span className="mini-sticker">AI PICK ✦</span>
        <img src={boy} alt="Smart outfit inspiration" />
      </div>
    );
  }

  if (type === "tryon") {
    return (
      <div className="feature-visual tryon-visual">
        <div className="tryon-photo tryon-person">
          <img src={girl} alt="Virtual try-on model" />
        </div>
        <span className="tryon-arrow">→</span>
        <div className="tryon-photo tryon-clothes">
          <img src={clothes} alt="Wardrobe pieces" />
        </div>
      </div>
    );
  }

  if (type === "buy") {
    return (
      <div className="feature-visual buy-visual">
        <img src={clothes} alt="Wardrobe pieces being evaluated" />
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
  return (
    <main className="dressme">
      <header className="site-header">
        <a className="brand" href="#home" aria-label="DressMe home">
          Dress<span>Me</span><sup>✦</sup>
        </a>

        <nav className="main-nav" aria-label="Main navigation">
          <a href="#home" className="active">Home</a>
          <a href="#features">Features</a>
          <a href="#how">How it works</a>
        </nav>

        <div className="header-actions">
          <a className="login" href="#login">Log in</a>
          <a className="button button-pink button-small" href="#signup">
            <span>Sign up</span><b>→</b>
          </a>
        </div>
      </header>

      <section className="hero" id="home">
        <div className="hero-copy">
          <span className="hero-kicker">YOUR DIGITAL CLOSET, OBVIOUSLY ✦</span>

          <h1>
            <span>Your closet</span>
            <span>has a lot</span>
            <em>to say.</em>
          </h1>

          <p>
            DressMe is the AI stylist for the closet you already own.
            Build outfits for every plan, skip the bad buys, and find the
            missing piece in Tunisia.
          </p>

          <div className="hero-actions">
            <a className="button button-pink button-large" href="#features">
              <span>Open my closet</span><b>→</b>
            </a>
            <a className="secondary-link" href="#features">
              See what it does <b>↓</b>
            </a>
          </div>

          <div className="hero-signature">
            <i />
            <span>Clothes. Plans. Places. Looks. You.</span>
            <b>♡</b>
          </div>
        </div>

        <div className="hero-collage">
          <span className="hero-caption">
            <i>No dress code.</i>
            <b>Just your style.</b>
          </span>

          <div className="duo-wrap">
            <span className="duo-backdrop duo-backdrop-yellow" />
            <span className="duo-backdrop duo-backdrop-pink" />
            <img className="duo-image" src={duo} alt="DressMe fashion duo" />
          </div>

          <div className="speech speech-en">
            <small>DRESSME ✦</small>
            <strong>What are we wearing today?</strong>
            <span>Let&apos;s start with your closet.</span>
          </div>

          <div className="speech speech-tn">
            <small>TUNIS MODE</small>
            <strong>Chnowa nelbes lyoum?</strong>
            <span>Haja men dressing mte3ek ♡</span>
          </div>

          <figure className="polaroid polaroid-left">
            <i className="tape tape-pink" />
            <img src={les2} alt="Fashion inspiration in a store" />
            <figcaption>found the vibe ✦</figcaption>
          </figure>

          <figure className="polaroid polaroid-right">
            <i className="tape tape-yellow" />
            <img src={clothes3} alt="Street style inspiration" />
            <figcaption>save this look? ♡</figcaption>
          </figure>

          <img className="floating-prop prop-phone" src={tel} alt="" aria-hidden="true" />
          <img className="floating-prop prop-khomsa" src={khomsa} alt="" aria-hidden="true" />

          <span className="hero-doodle doodle-star">✦</span>
          <span className="hero-doodle doodle-heart">♡</span>
          <span className="hero-doodle doodle-arrow">↝</span>
          <span className="hero-microcopy">same closet. more possibilities.</span>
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

              <a className="feature-button" href={`#${feature.id}`}>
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
    </main>
  );
}
