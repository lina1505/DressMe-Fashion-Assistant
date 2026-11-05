import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { gsap } from "gsap";
import { ArrowLeft, ArrowRight, Eye, EyeOff, LockKeyhole, Mail, UserRound } from "lucide-react";
import loginBackground from "../assets/login.png";
import khomsa from "../assets/khomsa.png";
import "./AuthPage.css";

const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function AuthPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, signIn, signUp } = useAuth();
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState('');
  const rootRef = useRef(null);
  const formRef = useRef(null);
  const curtainRef = useRef(null);
  const busyRef = useRef(false);
  const [mode, setMode] = useState(location.pathname === "/login" ? "login" : "signup");
  const [visible, setVisible] = useState(false);
  const [values, setValues] = useState({ name: "", email: "", password: "", confirm: "" });
  const [errors, setErrors] = useState({});
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const ctx = gsap.context(() => {
      const tl = gsap.timeline();
      tl.fromTo(".auth-curtain", { autoAlpha: 1 }, { autoAlpha: 0, duration: 1.1, ease: "power2.inOut" }, 0)
        .fromTo(".auth-left-copy > *", { opacity: 0, y: 20 }, { opacity: 1, y: 0, duration: .85, stagger: .11, ease: "power3.out" }, .3)
        .fromTo(".auth-panel", { opacity: 0, y: 22 }, { opacity: 1, y: 0, duration: .95, ease: "power3.out" }, .35)
        .fromTo(".auth-light-sweep", { xPercent: -115, opacity: 0 }, { xPercent: 135, opacity: .55, duration: 1.8, ease: "sine.inOut" }, 0);
      gsap.to(".auth-khomsa-main", { y: -13, rotation: 6, duration: 3.6, yoyo: true, repeat: -1, ease: "sine.inOut" });
      gsap.to(".auth-khomsa-mini", { y: 9, rotation: -9, duration: 4.5, yoyo: true, repeat: -1, ease: "sine.inOut" });
      gsap.to(".auth-glow", { opacity: .46, duration: 4.5, yoyo: true, repeat: -1, ease: "sine.inOut" });
      // Almost imperceptible camera drift gives the photograph a living quality.
      gsap.to(".auth-photo", { x: -5, y: 3, scale: 1.018, duration: 12, yoyo: true, repeat: -1, ease: "sine.inOut" });
      gsap.to(".auth-photo-light", { x: 18, opacity: .26, duration: 9, yoyo: true, repeat: -1, ease: "sine.inOut" });
    }, rootRef);
    return () => ctx.revert();
  }, []);

  useEffect(() => {
    const next = location.pathname === "/login" ? "login" : "signup";
    if (next !== mode) switchMode(next, false);
    // The route is also synchronized by the tab handler.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname]);

  function switchMode(next, updateUrl = true) {
    if (next === mode || busyRef.current || submitting) return;
    busyRef.current = true;
    gsap.to(formRef.current, {
      opacity: 0, y: 12, filter: "blur(5px)", duration: .2, ease: "power2.in",
      onComplete: () => {
        setMode(next);
        setErrors({});
        setNotice("");
        setServerError('');
        setVisible(false);
        if (updateUrl) navigate(next === "login" ? "/login" : "/signup", { replace: true });
        requestAnimationFrame(() => {
          gsap.fromTo(formRef.current, { opacity: 0, y: -10, filter: "blur(5px)" }, {
            opacity: 1, y: 0, filter: "blur(0px)", duration: .43, ease: "power3.out",
            onComplete: () => { busyRef.current = false; }
          });
        });
      }
    });
  }

  function goHome() {
    if (busyRef.current) return;
    busyRef.current = true;
    sessionStorage.setItem("dressme-auth-return", "1");
    gsap.timeline({ onComplete: () => navigate("/") })
      .to(".auth-panel, .auth-left-copy", { opacity: 0, y: 12, duration: .32, ease: "power2.in" }, 0)
      .fromTo(curtainRef.current, { autoAlpha: 0 }, { autoAlpha: 1, duration: .8, ease: "sine.inOut" }, .08);
  }

  function update(key, value) {
    setValues(v => ({ ...v, [key]: value }));
    setErrors(e => ({ ...e, [key]: "" }));
    setNotice("");
    setServerError('');
  }

  async function submit(event) {
    event.preventDefault();
    const e = {};
    if (mode === "signup" && values.name.trim().length < 2) e.name = "Au moins 2 caractères.";
    if (!emailPattern.test(values.email.trim())) e.email = "Adresse email invalide.";
    if (values.password.length < 8) e.password = "Au moins 8 caractères.";
    if (mode === "signup" && values.confirm !== values.password) e.confirm = "Les mots de passe ne correspondent pas.";
    setErrors(e);
    if (Object.keys(e).length) {
      gsap.fromTo(formRef.current, { x: -5 }, { x: 0, duration: .45, ease: "elastic.out(1,.3)" });
      return;
    }
    setSubmitting(true);
    setServerError('');
    try {
      const email = values.email.trim().toLowerCase();
      if (mode === 'signup') await signUp({ name: values.name.trim(), email, password: values.password });
      else await signIn({ email, password: values.password });
      const destination = mode === 'signup' ? '/style-quiz' : (location.state?.from?.pathname || '/closet');
      navigate(destination.startsWith('/') && !['/login','/signup'].includes(destination) ? destination : '/closet', { replace: true });
    } catch (error) {
      setServerError(error.message || 'Could not connect. Please try again.');
    } finally { setSubmitting(false); }
  }

  if (user) return <main className="dm-app-loading"><p>You are already signed in ♡</p>
    <button type="button" onClick={() => navigate('/closet', {replace:true})}>Open My Closet</button></main>;

  return (
    <main className="auth-page" ref={rootRef} style={{ "--auth-bg": `url(${loginBackground})` }}>
      <div className="auth-photo" aria-hidden="true" />
      <div className="auth-glow" aria-hidden="true" />
      <div className="auth-photo-light" aria-hidden="true" />
      <div className="auth-light-sweep" aria-hidden="true" />
      <div className="auth-ambient" aria-hidden="true">
        <div className="auth-khomsa-halo"><img className="auth-khomsa-main" src={khomsa} alt="" /></div>
        <img className="auth-khomsa-mini" src={khomsa} alt="" />
        <span className="auth-spark auth-spark-one">✧</span>
        <span className="auth-spark auth-spark-two">✦</span>
        <span className="auth-spark auth-spark-three">♡</span>
        <span className="auth-spark auth-spark-four">✳</span>
        <span className="auth-spark auth-spark-five">✧</span>
      </div>
      <button className="auth-back" type="button" onClick={goHome}><ArrowLeft size={17} /> Back home</button>
      <section className="auth-left" aria-label="DressMe fashion universe">
        <div className="auth-left-copy">
          <span className="auth-editorial-tag">As if !</span>
          <h1><em>Major Closet</em><br /><em>Energy</em></h1>
         
          <span className="auth-tunisian-note">Khali stylek yahki alik ✦</span>
        </div>
        <span className="auth-location">FROM EVERY CORNER OF TUNISIA ✦</span>
      </section>
      <section className="auth-right" aria-label="Account access">
        <div className="auth-panel">
          <div className="auth-brand">Dress<span>Me</span><sup>✦</sup><small>YOUR DIGITAL CLOSET, OBVIOUSLY.</small></div>
          <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
            <button type="button" role="tab" aria-selected={mode === "signup"} className={mode === "signup" ? "selected" : ""} onClick={() => switchMode("signup")}>Sign up</button>
            <button type="button" role="tab" aria-selected={mode === "login"} className={mode === "login" ? "selected" : ""} onClick={() => switchMode("login")}>Log in</button>
          </div>
          <div className="auth-form-area" ref={formRef}>
            <h2 className="auth-heading">{mode === "signup" ? <>Welcome to <em>your era.</em></> : <>Your closet <em>missed you.</em></>}</h2>
            <p className="auth-subtitle">{mode === "signup" ? "Join DressMe and make more of what you already own." : "Back for another look? Pick up right where you left off."}</p>
            <form onSubmit={submit} noValidate>
              {mode === "signup" && <div className="auth-field"><label htmlFor="auth-name">YOUR NAME</label><div className="auth-input-wrap"><UserRound size={18}/><input id="auth-name" autoComplete="name" placeholder="What should we call you?" value={values.name} onChange={e => update("name", e.target.value)} /></div>{errors.name && <span className="auth-error">{errors.name}</span>}</div>}
              <div className="auth-field"><label htmlFor="auth-email">EMAIL ADDRESS</label><div className="auth-input-wrap"><Mail size={18}/><input id="auth-email" type="email" autoComplete="email" placeholder="you@example.com" value={values.email} onChange={e => update("email", e.target.value)} /></div>{errors.email && <span className="auth-error">{errors.email}</span>}</div>
              <div className="auth-field"><label htmlFor="auth-password">PASSWORD</label><div className="auth-input-wrap"><LockKeyhole size={18}/><input id="auth-password" type={visible ? "text" : "password"} autoComplete={mode === "signup" ? "new-password" : "current-password"} placeholder="At least 8 characters" value={values.password} onChange={e => update("password", e.target.value)} /><button className="auth-eye" type="button" aria-label={visible ? "Hide password" : "Show password"} onClick={() => setVisible(v => !v)}>{visible ? <EyeOff size={18}/> : <Eye size={18}/>}</button></div>{errors.password && <span className="auth-error">{errors.password}</span>}</div>
              {mode === "signup" && <div className="auth-field"><label htmlFor="auth-confirm">CONFIRM PASSWORD</label><div className="auth-input-wrap"><LockKeyhole size={18}/><input id="auth-confirm" type={visible ? "text" : "password"} autoComplete="new-password" placeholder="One more time" value={values.confirm} onChange={e => update("confirm", e.target.value)} /></div>{errors.confirm && <span className="auth-error">{errors.confirm}</span>}</div>}
              {mode === "login" && <div className="auth-options"><button type="button" onClick={() => setNotice("Password reset is not included in this prototype. Ask your team administrator for a demo account.")}>Forgot password?</button></div>}
              <button className="auth-submit" type="submit" disabled={submitting}>{submitting ? "CONNECTING…" : mode === "signup" ? "CREATE MY CLOSET" : "OPEN MY CLOSET"}<ArrowRight size={21}/></button>
            </form>
            {serverError && <p className="auth-notice dm-auth-server-error" role="alert">{serverError}</p>}
            {notice && <p className="auth-notice" role="status">{notice}</p>}
            <p className="auth-bottom">{mode === "signup" ? "Already part of the club?" : "New around here?"} <button type="button" onClick={() => switchMode(mode === "signup" ? "login" : "signup")}>{mode === "signup" ? "Log in" : "Sign up"}</button></p>
          </div>
          <div className="auth-signature">✦ Chnowa nelbes lyouma ? YOUR CLOTHES. ✦</div>
        </div>
      </section>
      <div className="auth-curtain" ref={curtainRef} aria-hidden="true" />
    </main>
  );
}
