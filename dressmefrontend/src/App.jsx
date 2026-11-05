import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import LandingPage from './pages/LandingPage';
import ClosetPage from './pages/ClosetPage';
import AuthPage from './pages/AuthPage';
import ChatWithCher from './pages/ChatWithCher';
import VirtualTryOnPage from './pages/VirtualTryOnPage';
import MyLooksPage from './pages/MyLooksPage';
import MyProfilePage from './pages/MyProfilePage';
import StyleQuizPage from './pages/StyleQuizPage';
import CherMetricsPage from './pages/CherMetricsPage';
import ShopPage from './pages/ShopPage';
import ShouldIBuyPage from './pages/ShouldIBuyPage';

function ProtectedRoute({ children }) {
  const { user, loading, startupError, refresh } = useAuth();
  const location = useLocation();
  if (loading) return <div className="dm-app-loading" role="status">✦ Finding your closet…</div>;
  if (startupError) return <div className="dm-app-loading" role="alert">
    <p>DressMe could not reach your account.</p><small>{startupError}</small>
    <button type="button" onClick={refresh}>Retry connection</button>
  </div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />;
  return children;
}

function ClosetRoute() {
  const navigate = useNavigate();
  return <ClosetPage onBack={() => navigate('/')} />;
}

function AppRoutes() {
  return <Routes>
    <Route path="/" element={<LandingPage />} />
    <Route path="/login" element={<AuthPage />} />
    <Route path="/signup" element={<AuthPage />} />
    <Route path="/closet" element={<ProtectedRoute><ClosetRoute /></ProtectedRoute>} />
    <Route path="/mirror" element={<ProtectedRoute><VirtualTryOnPage /></ProtectedRoute>} />
    <Route path="/profile" element={<ProtectedRoute><MyProfilePage /></ProtectedRoute>} />
    <Route path="/style-quiz" element={<ProtectedRoute><StyleQuizPage /></ProtectedRoute>} />
    <Route path="/shop" element={<ProtectedRoute><ShopPage /></ProtectedRoute>} />
    <Route path="/should-i-buy" element={<ProtectedRoute><ShouldIBuyPage /></ProtectedRoute>} />
    <Route path="/looks" element={<ProtectedRoute><MyLooksPage /></ProtectedRoute>} />
    <Route path="/chat-with-cher" element={<ProtectedRoute><ChatWithCher /></ProtectedRoute>} />
    <Route path="/cher-metrics" element={<CherMetricsPage />} />
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes>;
}

export default function App() {
  return <BrowserRouter><AuthProvider><AppRoutes /></AuthProvider></BrowserRouter>;
}
