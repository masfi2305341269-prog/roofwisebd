import React, { useState, useEffect } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation, Link } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { api, getAdminPanelToken, setAdminPanelToken, clearAdminPanelToken } from './services/api';
import { Navbar } from './components/common/Navbar';
import { Footer } from './components/common/Footer';
import { HomePage } from './pages/HomePage';
import { SolarAssessmentPage } from './pages/SolarAssessmentPage';
import { RecommendationDashboardPage } from './pages/RecommendationDashboardPage';
import { GenerationPredictionPage } from './pages/GenerationPredictionPage';
import { DustDetectionPage } from './pages/DustDetectionPage';
import { BatteryOptimizerPage } from './pages/BatteryOptimizerPage';
import { SystemStatusPage } from './pages/SystemStatusPage';
import { LoginPage } from './pages/LoginPage';
import { RegisterPage } from './pages/RegisterPage';
import { VerifyEmailPage } from './pages/VerifyEmailPage';
import { ForgotPasswordPage } from './pages/ForgotPasswordPage';
import { UserProfilePage } from './pages/UserProfilePage';
import { UserDashboardPage } from './pages/UserDashboardPage';
import { AdminLoginPage } from './pages/AdminLoginPage';
import { AdminDashboardPage } from './pages/AdminDashboardPage';
import { AuthCallbackPage } from './pages/AuthCallbackPage';

// Route Guard for Authenticated Users
const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="w-8 h-8 border-3 border-forest-900 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <>{children}</>;
};

// Route Guard for Administrators (supports either Admin RBAC Login OR server ADMIN_PANEL_TOKEN)
const AdminRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isAdmin, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="w-8 h-8 border-3 border-amber-500 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!isAuthenticated || !isAdmin) {
    return <Navigate to="/admin/login" replace />;
  }

  return <>{children}</>;
};

const ProtectedAdminPortal: React.FC = () => {
  const { isAuthenticated, isAdmin, isLoading } = useAuth();
  const [tokenInput, setTokenInput] = useState('');
  const [tokenVerified, setTokenVerified] = useState(false);
  const [verifying, setVerifying] = useState(Boolean(getAdminPanelToken()));
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    const existing = getAdminPanelToken();
    if (!existing) {
      setVerifying(false);
      return;
    }
    api
      .getAdminModelsArtifacts()
      .then(() => {
        setTokenVerified(true);
      })
      .catch(() => {
        clearAdminPanelToken();
        setTokenVerified(false);
      })
      .finally(() => setVerifying(false));
  }, []);

  if (isLoading || verifying) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="w-8 h-8 border-3 border-amber-500 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if ((isAuthenticated && isAdmin) || tokenVerified) {
    return <AdminDashboardPage onTokenLogout={() => setTokenVerified(false)} />;
  }

  const handleTokenUnlock = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    setVerifying(true);
    try {
      setAdminPanelToken(tokenInput);
      await api.getAdminModelsArtifacts();
      setTokenVerified(true);
      setTokenInput('');
    } catch (err: any) {
      clearAdminPanelToken();
      setTokenVerified(false);
      setAuthError(err?.message || 'Invalid admin token or administrative access denied.');
    } finally {
      setVerifying(false);
    }
  };

  return (
    <div className="min-h-[82vh] flex items-center justify-center py-12 px-4 bg-slate-900">
      <div className="max-w-md w-full bg-slate-800 p-8 rounded-2xl shadow-2xl border border-slate-700 space-y-6">
        <div className="text-center">
          <h2 className="text-2xl font-black text-white tracking-tight">Protected Admin Panel</h2>
          <p className="mt-2 text-xs text-slate-400">
            Enter the environment-configured Admin Token or sign in with an Administrator account.
          </p>
        </div>

        {authError && (
          <div
            data-testid="admin-token-error"
            className="rounded-xl bg-rose-950/70 border border-rose-800 p-3 text-xs text-rose-200"
          >
            {authError}
          </div>
        )}

        <form onSubmit={handleTokenUnlock} className="space-y-4">
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-300 mb-1.5">
              Admin Access Token
            </label>
            <input
              type="password"
              required
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="Enter ADMIN_PANEL_TOKEN"
              data-testid="admin-token-input"
              className="w-full px-3.5 py-2.5 bg-slate-900 border border-slate-700 rounded-xl text-white placeholder-slate-500 text-sm focus:outline-none focus:ring-2 focus:ring-amber-500"
            />
          </div>
          <button
            type="submit"
            data-testid="admin-token-submit"
            className="w-full py-2.5 px-4 rounded-xl text-sm font-bold text-slate-950 bg-amber-400 hover:bg-amber-300 transition-colors cursor-pointer"
          >
            Unlock Admin Panel
          </button>
        </form>

        <div className="pt-4 border-t border-slate-700 text-center">
          <Link
            to="/admin/login"
            className="text-xs font-semibold text-amber-400 hover:text-amber-300 underline"
          >
            Or sign in with Administrator Email &amp; Password →
          </Link>
        </div>
      </div>
    </div>
  );
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <Router>
        <div className="flex flex-col min-h-screen bg-slate-50 text-slate-800">
          <Navbar />
          <main className="flex-1">
            <Routes>
              {/* Public Core Solar Features */}
              <Route path="/" element={<HomePage />} />
              <Route path="/assessment" element={<SolarAssessmentPage />} />
              <Route path="/recommendations" element={<RecommendationDashboardPage />} />
              <Route path="/generation" element={<GenerationPredictionPage />} />
              <Route path="/dust" element={<DustDetectionPage />} />
              <Route path="/battery" element={<BatteryOptimizerPage />} />
              <Route path="/status" element={<SystemStatusPage />} />

              {/* Authentication Routes */}
              <Route path="/login" element={<LoginPage />} />
              <Route path="/register" element={<RegisterPage />} />
              <Route path="/verify-email" element={<VerifyEmailPage />} />
              <Route path="/forgot-password" element={<ForgotPasswordPage />} />
              <Route path="/reset-password" element={<ForgotPasswordPage />} />
              {/* Supabase Auth email confirmation / password reset callback */}
              <Route path="/auth/callback" element={<AuthCallbackPage />} />


              {/* Protected User Routes */}
              <Route
                path="/profile"
                element={
                  <ProtectedRoute>
                    <UserProfilePage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/dashboard"
                element={
                  <ProtectedRoute>
                    <UserDashboardPage />
                  </ProtectedRoute>
                }
              />

              {/* Administrator Portal Routes */}
              <Route path="/admin" element={<ProtectedAdminPortal />} />
              <Route path="/admin/login" element={<AdminLoginPage />} />
              <Route
                path="/admin/dashboard"
                element={
                  <AdminRoute>
                    <AdminDashboardPage />
                  </AdminRoute>
                }
              />

              {/* Catch-all fallback */}
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </main>
          <Footer />
        </div>
      </Router>
    </AuthProvider>
  );
};

export default App;
