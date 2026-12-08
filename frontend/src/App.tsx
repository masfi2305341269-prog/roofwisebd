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
import { ResetPasswordPage } from './pages/ResetPasswordPage';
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

// Route Guard for Administrators (supports role === 'admin' user login + optional token fallback)
const AdminRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isAdmin, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="w-8 h-8 border-3 border-amber-500 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (!isAdmin) {
    return (
      <div className="min-h-[75vh] flex items-center justify-center px-4">
        <div
          data-testid="admin-access-denied"
          className="max-w-md w-full bg-white p-8 rounded-2xl border border-rose-200 shadow-sm text-center space-y-4"
        >
          <h2 className="text-xl font-extrabold text-rose-700">Access Denied — Admin Only</h2>
          <p className="text-sm text-slate-600">
            Your signed-in account does not have administrator privileges (<code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">role = 'admin'</code>).
          </p>
          <div className="pt-2 flex justify-center gap-3">
            <Link
              to="/"
              className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-100 hover:bg-slate-200 text-slate-800"
            >
              Back to Home
            </Link>
            <Link
              to="/dashboard"
              className="px-4 py-2 rounded-xl text-xs font-bold bg-forest-900 hover:bg-forest-800 text-white"
            >
              My Dashboard
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return <>{children}</>;
};

const ProtectedAdminPortal: React.FC = () => {
  const { user, isAuthenticated, isAdmin, isLoading } = useAuth();
  const location = useLocation();
  const [tokenInput, setTokenInput] = useState('');
  const [tokenVerified, setTokenVerified] = useState(false);
  const [showTokenFallback, setShowTokenFallback] = useState(false);
  const [verifying, setVerifying] = useState(Boolean(getAdminPanelToken()));
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    if (isAuthenticated && isAdmin) {
      setVerifying(false);
      return;
    }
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
  }, [isAuthenticated, isAdmin]);

  if (isLoading || verifying) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="w-8 h-8 border-3 border-amber-500 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  // Primary path: logged-in admin user loads /admin directly with no extra token prompt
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

  // Logged-in non-admin user: clear Access Denied / Admin Only screen
  if (isAuthenticated && !isAdmin) {
    return (
      <div className="min-h-[78vh] flex items-center justify-center px-4">
        <div
          data-testid="admin-access-denied"
          className="max-w-md w-full bg-white p-8 rounded-2xl border border-rose-200 shadow-sm text-center space-y-4"
        >
          <h2 className="text-xl font-extrabold text-rose-700">Access Denied — Admin Only</h2>
          <p className="text-sm text-slate-600">
            Account <strong>{user?.email}</strong> has role <code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">{user?.role}</code>. Administrator privileges are required to view <code className="text-xs">/admin</code>.
          </p>
          <div className="pt-2 flex justify-center gap-3">
            <Link
              to="/"
              className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-100 hover:bg-slate-200 text-slate-800"
            >
              Back to Home
            </Link>
            <Link
              to="/dashboard"
              className="px-4 py-2 rounded-xl text-xs font-bold bg-forest-900 hover:bg-forest-800 text-white"
            >
              My Dashboard
            </Link>
          </div>
        </div>
      </div>
    );
  }

  // Logged-out visitor: prompt normal account login (redirects right back to /admin),
  // with optional collapsed ADMIN_PANEL_TOKEN fallback.
  return (
    <div className="min-h-[82vh] flex items-center justify-center py-12 px-4 bg-slate-900">
      <div className="max-w-md w-full bg-slate-800 p-8 rounded-2xl shadow-2xl border border-slate-700 space-y-6">
        <div className="text-center">
          <h2 className="text-2xl font-black text-white tracking-tight">Admin Only — Sign In Required</h2>
          <p className="mt-2 text-xs text-slate-400 leading-relaxed">
            Sign in with an account whose role is set to <code className="text-amber-300">admin</code> to access the RoofwiseBD Admin Panel directly.
          </p>
        </div>

        <div className="space-y-3">
          <Link
            to="/login"
            state={{ from: location }}
            data-testid="admin-signin-redirect-btn"
            className="block w-full text-center py-3 px-4 rounded-xl text-sm font-bold text-slate-950 bg-amber-400 hover:bg-amber-300 transition-colors"
          >
            Sign In to Continue →
          </Link>
          <Link
            to="/admin/login"
            className="block w-full text-center py-2.5 px-4 rounded-xl text-xs font-semibold text-slate-300 bg-slate-900/70 hover:bg-slate-900 border border-slate-700 transition-colors"
          >
            Legacy Administrator Login (/admin/login)
          </Link>
        </div>

        <div className="pt-4 border-t border-slate-700">
          <button
            type="button"
            onClick={() => setShowTokenFallback((v) => !v)}
            data-testid="toggle-admin-token-fallback"
            className="w-full text-center text-xs font-medium text-slate-400 hover:text-amber-300 cursor-pointer"
          >
            {showTokenFallback ? 'Hide optional Admin Token login' : 'Optional: Unlock with ADMIN_PANEL_TOKEN'}
          </button>

          {showTokenFallback && (
            <form onSubmit={handleTokenUnlock} className="mt-4 space-y-3">
              {authError && (
                <div
                  data-testid="admin-token-error"
                  className="rounded-xl bg-rose-950/70 border border-rose-800 p-3 text-xs text-rose-200"
                >
                  {authError}
                </div>
              )}
              <input
                type="password"
                required
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="Enter ADMIN_PANEL_TOKEN"
                data-testid="admin-token-input"
                className="w-full px-3.5 py-2.5 bg-slate-900 border border-slate-700 rounded-xl text-white placeholder-slate-500 text-sm focus:outline-none focus:ring-2 focus:ring-amber-500"
              />
              <button
                type="submit"
                data-testid="admin-token-submit"
                className="w-full py-2.5 px-4 rounded-xl text-xs font-bold text-slate-950 bg-amber-400 hover:bg-amber-300 transition-colors cursor-pointer"
              >
                Unlock with Token
              </button>
            </form>
          )}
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
              <Route path="/reset-password" element={<ResetPasswordPage />} />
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
