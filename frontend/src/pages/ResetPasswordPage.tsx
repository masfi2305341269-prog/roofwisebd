import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Lock, KeyRound, AlertCircle, CheckCircle2, Sun, Loader2, ArrowRight } from 'lucide-react';
import { supabase } from '../services/supabase';
import { api } from '../services/api';

const IS_SUPABASE_MODE = (import.meta.env.VITE_AUTH_MODE || 'legacy') === 'supabase';

export const ResetPasswordPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const tokenFromUrl = searchParams.get('token') || '';
  const isLegacyFlow = !IS_SUPABASE_MODE || Boolean(tokenFromUrl);

  const [checkingSession, setCheckingSession] = useState(!isLegacyFlow);
  const [sessionReady, setSessionReady] = useState(isLegacyFlow);
  const [token, setToken] = useState(tokenFromUrl);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    if (isLegacyFlow) {
      setCheckingSession(false);
      setSessionReady(true);
      return;
    }

    let cancelled = false;

    const { data: { subscription } } = supabase.auth.onAuthStateChange((event, session) => {
      if (cancelled) return;
      if (event === 'PASSWORD_RECOVERY' || (event === 'SIGNED_IN' && session)) {
        setSessionReady(true);
        setCheckingSession(false);
        setError(null);
      }
    });

    const initRecoverySession = async () => {
      try {
        const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ''));
        const errorDesc =
          searchParams.get('error_description') || hashParams.get('error_description');
        if (errorDesc) {
          throw new Error(errorDesc);
        }

        const { data: { session }, error: sessionErr } = await supabase.auth.getSession();
        if (sessionErr) throw new Error(sessionErr.message);

        if (session) {
          if (!cancelled) {
            setSessionReady(true);
            setCheckingSession(false);
          }
          return;
        }

        // PKCE flow: exchange ?code= in URL for a recovery session if not already exchanged
        if (searchParams.get('code')) {
          const { data, error: exchangeErr } = await supabase.auth.exchangeCodeForSession(
            window.location.href
          );
          if (exchangeErr) throw new Error(exchangeErr.message);
          if (data.session && !cancelled) {
            setSessionReady(true);
            setCheckingSession(false);
            return;
          }
        }

        if (!cancelled) {
          setError(
            'Your password reset link is missing, invalid, or has expired. Please request a new reset email.'
          );
          setCheckingSession(false);
        }
      } catch (err: any) {
        if (!cancelled) {
          setError(err.message || 'Unable to verify your password reset link.');
          setCheckingSession(false);
        }
      }
    };

    initRecoverySession();

    return () => {
      cancelled = true;
      subscription.unsubscribe();
    };
  }, [isLegacyFlow, searchParams]);

  const handleResetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (newPassword.length < 8) {
      setError('Password must be at least 8 characters long.');
      return;
    }
    if (!/[a-zA-Z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setError('Password must contain at least one letter and one digit.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      if (!isLegacyFlow) {
        const { error: updateErr } = await supabase.auth.updateUser({ password: newPassword });
        if (updateErr) throw new Error(updateErr.message);

        localStorage.removeItem('pending_password_reset');

        try {
          await api.provisionProfile();
        } catch {
          // Profile may already exist or link on next sign-in
        }

        await supabase.auth.signOut().catch(() => {});
      } else {
        if (!token.trim()) {
          throw new Error('Please enter your reset token.');
        }
        await api.resetPassword(token.trim(), newPassword);
        localStorage.removeItem('pending_password_reset');
      }

      setSuccess(true);
      setTimeout(() => navigate('/login', { replace: true }), 1800);
    } catch (err: any) {
      setError(err.message || 'Unable to update your password. Please try requesting a new reset link.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-[80vh] flex items-center justify-center py-12 px-4 sm:px-6 lg:px-8 bg-slate-50">
      <div className="max-w-md w-full space-y-6 bg-white p-8 rounded-2xl shadow-xl border border-slate-100">
        <div className="text-center">
          <div className="mx-auto h-12 w-12 bg-amber-50 text-amber-600 rounded-xl flex items-center justify-center mb-4">
            {checkingSession ? (
              <Loader2 className="h-7 w-7 animate-spin" />
            ) : success ? (
              <CheckCircle2 className="h-7 w-7 text-emerald-600" />
            ) : (
              <Sun className="h-7 w-7" />
            )}
          </div>
          <h2 className="text-3xl font-extrabold text-slate-900">
            {success ? 'Password Updated' : 'Set New Password'}
          </h2>
          <p className="mt-2 text-sm text-slate-600">
            {checkingSession
              ? 'Verifying your password reset link...'
              : success
              ? 'Your password has been updated. Redirecting you to sign in...'
              : 'Enter a strong new password for your RoofwiseBD account.'}
          </p>
        </div>

        {error && (
          <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-3 rounded-xl flex items-start gap-3 text-sm">
            <AlertCircle className="w-5 h-5 shrink-0 mt-0.5 text-rose-500" />
            <span>{error}</span>
          </div>
        )}

        {success && (
          <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-4 rounded-xl space-y-3 text-sm text-center">
            <p>Your password has been updated successfully.</p>
            <Link
              to="/login"
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 bg-forest-900 text-white rounded-xl font-bold hover:bg-forest-800 transition-colors"
            >
              Sign In with New Password <ArrowRight className="w-4 h-4" />
            </Link>
          </div>
        )}

        {!checkingSession && !sessionReady && !success && (
          <div className="text-center space-y-3 pt-2">
            <Link
              to="/forgot-password"
              className="w-full inline-flex items-center justify-center gap-2 py-3 px-4 rounded-xl text-sm font-bold text-white bg-forest-900 hover:bg-forest-800 transition-all"
            >
              Request New Reset Link
            </Link>
            <div>
              <Link
                to="/login"
                className="text-sm font-semibold text-forest-800 hover:underline"
              >
                Back to Sign In
              </Link>
            </div>
          </div>
        )}

        {!checkingSession && sessionReady && !success && (
          <form className="mt-6 space-y-4" onSubmit={handleResetPassword}>
            {isLegacyFlow && (
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">
                  Reset Token
                </label>
                <div className="relative">
                  <KeyRound className="absolute left-3.5 top-3.5 h-5 w-5 text-slate-400" />
                  <input
                    type="text"
                    required
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    placeholder="Paste your reset token"
                    className="pl-11 w-full px-4 py-3 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-forest-600 focus:border-transparent text-sm"
                  />
                </div>
              </div>
            )}

            <div>
              <label className="block text-sm font-semibold text-slate-700 mb-1">
                New Password
              </label>
              <div className="relative">
                <Lock className="absolute left-3.5 top-3.5 h-5 w-5 text-slate-400" />
                <input
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Min. 8 chars, letters + digits"
                  className="pl-11 w-full px-4 py-3 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-forest-600 focus:border-transparent text-sm"
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-semibold text-slate-700 mb-1">
                Confirm New Password
              </label>
              <div className="relative">
                <Lock className="absolute left-3.5 top-3.5 h-5 w-5 text-slate-400" />
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter your new password"
                  className="pl-11 w-full px-4 py-3 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-forest-600 focus:border-transparent text-sm"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full flex items-center justify-center gap-2 py-3.5 px-4 rounded-xl shadow-md text-sm font-bold text-white bg-forest-900 hover:bg-forest-800 disabled:opacity-60 transition-all"
            >
              {loading ? 'Updating Password...' : 'Update Password'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
