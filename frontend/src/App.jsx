import React, { useEffect } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { apiFetch, renewSession } from './api/client';
import LandingPage from './pages/LandingPage';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import LobbyPage from './pages/LobbyPage';
import RoomPage from './pages/RoomPage';
import AdminPage from './pages/AdminPage';
import FeedbackPage from './pages/FeedbackPage';
import MessagesPage from './pages/MessagesPage';
import LocalLibraryPage from './pages/LocalLibraryPage';
import LinkGamesPage from './pages/LinkGamesPage';
import MyLocalGamesPage from './pages/MyLocalGamesPage';
import ForgotPasswordPage from './pages/ForgotPasswordPage';
import ResetPasswordPage from './pages/ResetPasswordPage';
import VerifyEmailPage from './pages/VerifyEmailPage';
import ResendVerificationPage from './pages/ResendVerificationPage';
import TournamentsPage from './pages/TournamentsPage';
import ProfilePage from './pages/ProfilePage';
import MameAchievementsPreviewPage from './pages/MameAchievementsPreviewPage';
import TournamentNotifications from './components/TournamentNotifications';
import DeveloperPortal from './features/developerShowcase/DeveloperPortal';
import GameReviews from './features/developerShowcase/GameReviews';
import DiscoverGames from './features/developerShowcase/DiscoverGames';
import TestBuyPage from './features/developerShowcase/TestBuyPage';
import DeveloperAccess from './features/developerShowcase/DeveloperAccess';
import HelpPage from './features/help/HelpPage';

function PrivateRoute({ children }) {
  const token = localStorage.getItem('token');

  useEffect(() => {
    if (!token) return undefined;

    const sendHeartbeat = () => {
      apiFetch('/auth/social/heartbeat', { method: 'POST' }).catch(() => {});
    };
    const renewActiveSession = () => renewSession().catch(() => {});
    sendHeartbeat();
    renewActiveSession();
    const heartbeatTimer = window.setInterval(sendHeartbeat, 30000);
    const renewalTimer = window.setInterval(renewActiveSession, 30 * 60 * 1000);
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') renewActiveSession();
    };
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      window.clearInterval(heartbeatTimer);
      window.clearInterval(renewalTimer);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [token]);

  return token ? (
    <>
      {children}
      <TournamentNotifications />
    </>
  ) : <Navigate to="/login" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/help" element={<PrivateRoute><HelpPage /></PrivateRoute>} />
      <Route path="/new-games" element={<PrivateRoute><DiscoverGames /></PrivateRoute>} />
      <Route path="/buy/test-game" element={<TestBuyPage />} />
      <Route path="/showcase" element={<Navigate to="/new-games" replace />} />
      <Route path="/developer-reviews" element={<PrivateRoute><GameReviews /></PrivateRoute>} />
      <Route path="/developers" element={<PrivateRoute><DeveloperAccess><DeveloperPortal /></DeveloperAccess></PrivateRoute>} />
      <Route path="/developers/showcase" element={<Navigate to="/new-games" replace />} />
      <Route path="/experiments/mame-retroachievements" element={<PrivateRoute><MameAchievementsPreviewPage /></PrivateRoute>} />
      <Route path="/" element={localStorage.getItem('token') ? <Navigate to="/lobby" replace /> : <LandingPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/resend-verification" element={<ResendVerificationPage />} />
      <Route
        path="/lobby"
        element={(
          <PrivateRoute>
            <LobbyPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/library"
        element={(
          <PrivateRoute>
            <LocalLibraryPage />
          </PrivateRoute>
        )}
      />
      <Route path="/link-games" element={<PrivateRoute><LinkGamesPage /></PrivateRoute>} />
      <Route
        path="/my-local-games"
        element={(
          <PrivateRoute>
            <MyLocalGamesPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/profile"
        element={(
          <PrivateRoute>
            <ProfilePage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/room/:roomCode"
        element={(
          <PrivateRoute>
            <RoomPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/tournaments"
        element={(
          <PrivateRoute>
            <TournamentsPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/tournaments/:code"
        element={(
          <PrivateRoute>
            <TournamentsPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/admin"
        element={(
          <PrivateRoute>
            <AdminPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/feedback"
        element={(
          <PrivateRoute>
            <FeedbackPage />
          </PrivateRoute>
        )}
      />
      <Route
        path="/messages"
        element={(
          <PrivateRoute>
            <MessagesPage />
          </PrivateRoute>
        )}
      />
    </Routes>
  );
}
