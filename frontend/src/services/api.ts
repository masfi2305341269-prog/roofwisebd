import {
  SolarRecommendationResponse,
  GenerationPredictionResponse,
  DustPredictionResponse,
  DustReadinessResponse,
  DustRulesConfig,
  DustLogEntry,
  AdminModelsArtifactsResponse,
  BatteryOptimizationResponse,
  SystemStatusResponse,
  User,
  AdminUserItem,
  AdminStats,
  SavedAssessmentRecord,
} from '../types';
import { getAccessToken } from './supabase';

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1';
const IS_SUPABASE_MODE = (import.meta.env.VITE_AUTH_MODE || 'legacy') === 'supabase';
const ADMIN_TOKEN_STORAGE_KEY = 'roofwise_admin_token';

export function getAdminPanelToken(): string {
  if (typeof window === 'undefined') return '';
  return window.sessionStorage.getItem(ADMIN_TOKEN_STORAGE_KEY) || '';
}

export function setAdminPanelToken(token: string): void {
  if (typeof window === 'undefined') return;
  const cleaned = token.trim();
  if (cleaned) {
    window.sessionStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, cleaned);
  } else {
    window.sessionStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
  }
}

export function clearAdminPanelToken(): void {
  if (typeof window === 'undefined') return;
  window.sessionStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
}

function getCsrfTokenFromCookie(): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(new RegExp('(^|;\\s*)roofwise_csrf_token=([^;]+)'));
  return match ? decodeURIComponent(match[2]) : null;
}

async function secureFetch(url: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers || {});
  const method = (options.method || 'GET').toUpperCase();

  // In Supabase mode, inject Supabase JWT as Bearer token for all requests
  // (admin routes use legacy cookie auth or X-Admin-Token and don't need Bearer unless missing)
  if (IS_SUPABASE_MODE && !headers.has('Authorization')) {
    const token = await getAccessToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }
  }

  // Attach session-scoped Admin Access Token if entered in /admin portal
  const adminToken = getAdminPanelToken();
  if (adminToken && url.includes('/admin/') && !headers.has('X-Admin-Token')) {
    headers.set('X-Admin-Token', adminToken);
  }

  // State-changing requests require CSRF token for cookie-based (legacy/admin) auth
  // Bearer-authenticated requests are inherently CSRF-safe (browser can't send custom
  // Authorization headers cross-origin without explicit CORS permission).
  if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method) && !headers.has('X-CSRF-Token')) {
    // Skip CSRF for Supabase-mode Bearer requests (backend verify_csrf also skips these)
    const hasBearer = headers.has('Authorization') && headers.get('Authorization')!.startsWith('Bearer ');
    if (!hasBearer) {
      let csrf = getCsrfTokenFromCookie();
      if (!csrf && !url.includes('/auth/csrf')) {
        try {
          const csrfRes = await fetch(`${API_BASE}/auth/csrf`, { credentials: 'include' });
          if (csrfRes.ok) {
            const data = await csrfRes.json();
            csrf = data.csrf_token;
          }
        } catch {
          // Fallback to cookie or proceeding
        }
      }
      if (csrf) {
        headers.set('X-CSRF-Token', csrf);
      }
    }
  }

  return fetch(url, {
    ...options,
    headers,
    credentials: 'include',
  });
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let errorDetail = 'API request failed';
    try {
      const errJson = await res.json();
      errorDetail = errJson.detail || errJson.message || JSON.stringify(errJson);
    } catch {
      errorDetail = `HTTP ${res.status}: ${res.statusText}`;
    }
    throw new Error(errorDetail);
  }
  return res.json();
}

export const api = {
  // CSRF Bootstrap
  async getCsrfToken(): Promise<{ csrf_token: string }> {
    const res = await secureFetch(`${API_BASE}/auth/csrf`);
    return handleResponse<{ csrf_token: string }>(res);
  },

  // Authentication & Session
  async register(data: { email: string; password: string; full_name: string; phone?: string; address?: string }): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<User>(res);
  },

  async verifyEmail(data: { email: string; otp: string }): Promise<{ message: string; email: string; email_verified: boolean }> {
    const res = await secureFetch(`${API_BASE}/auth/verify-email`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<{ message: string; email: string; email_verified: boolean }>(res);
  },

  async resendVerification(data: { email: string }): Promise<{ message: string; email: string; cooldown_seconds: number }> {
    const res = await secureFetch(`${API_BASE}/auth/resend-verification`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<{ message: string; email: string; cooldown_seconds: number }>(res);
  },

  async login(data: { email: string; password: string }): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<User>(res);
  },

  async adminLogin(data: { email: string; password: string }): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/admin/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<User>(res);
  },

  async logout(): Promise<{ message: string }> {
    const res = await secureFetch(`${API_BASE}/auth/logout`, {
      method: 'POST',
    });
    return handleResponse<{ message: string }>(res);
  },

  async getMe(): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/me`);
    return handleResponse<User>(res);
  },

  async provisionProfile(): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/provision-profile`, {
      method: 'POST',
    });
    return handleResponse<User>(res);
  },

  async linkLegacyAccount(legacyPassword: string): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/link-legacy-account`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ legacy_password: legacyPassword }),
    });
    return handleResponse<User>(res);
  },

  async updateProfile(data: { full_name?: string; phone?: string; address?: string }): Promise<User> {
    const res = await secureFetch(`${API_BASE}/auth/me`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<User>(res);
  },

  async changePassword(data: { current_password: string; new_password: string }): Promise<{ message: string }> {
    const res = await secureFetch(`${API_BASE}/auth/change-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<{ message: string }>(res);
  },

  async forgotPassword(email: string): Promise<{ message: string }> {
    const res = await secureFetch(`${API_BASE}/auth/forgot-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    return handleResponse<{ message: string }>(res);
  },

  async resetPassword(token: string, new_password: string): Promise<{ message: string }> {
    const res = await secureFetch(`${API_BASE}/auth/reset-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token, new_password }),
    });
    return handleResponse<{ message: string }>(res);
  },

  async getDevLastResetToken(email: string): Promise<{ email: string; token: string }> {
    const res = await secureFetch(`${API_BASE}/auth/dev/last-reset-token?email=${encodeURIComponent(email)}`);
    return handleResponse<{ email: string; token: string }>(res);
  },

  // User Assessments History & Claiming
  async getUserAssessments(): Promise<SavedAssessmentRecord[]> {
    const res = await secureFetch(`${API_BASE}/solar/user/assessments`);
    return handleResponse<SavedAssessmentRecord[]>(res);
  },

  async getSingleAssessment(id: number, claimToken?: string): Promise<SavedAssessmentRecord> {
    const headers: Record<string, string> = {};
    if (claimToken) {
      headers['X-Claim-Token'] = claimToken;
    }
    const res = await secureFetch(`${API_BASE}/solar/assessment/${id}`, { headers });
    return handleResponse<SavedAssessmentRecord>(res);
  },

  async claimAssessment(assessmentId: number, claimToken: string): Promise<{ message: string; assessment_id: number }> {
    const res = await secureFetch(`${API_BASE}/solar/assessment/${assessmentId}/claim`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ claim_token: claimToken }),
    });
    return handleResponse<{ message: string; assessment_id: number }>(res);
  },

  // Admin Endpoints
  async getAdminStats(): Promise<AdminStats> {
    const res = await secureFetch(`${API_BASE}/admin/stats`);
    return handleResponse<AdminStats>(res);
  },

  async getAdminUsers(): Promise<AdminUserItem[]> {
    const res = await secureFetch(`${API_BASE}/admin/users`);
    return handleResponse<AdminUserItem[]>(res);
  },

  async toggleUserStatus(userId: number, isActive: boolean): Promise<{ message: string }> {
    const res = await secureFetch(`${API_BASE}/admin/users/${userId}/status`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_active: isActive }),
    });
    return handleResponse<{ message: string }>(res);
  },

  async getAdminAssessments(limit: number = 50): Promise<any[]> {
    const res = await secureFetch(`${API_BASE}/admin/assessments?limit=${limit}`);
    return handleResponse<any[]>(res);
  },

  async getAdminModelsArtifacts(): Promise<AdminModelsArtifactsResponse> {
    const res = await secureFetch(`${API_BASE}/admin/models-artifacts`);
    return handleResponse<AdminModelsArtifactsResponse>(res);
  },

  async getAdminDustLogs(limit: number = 50): Promise<DustLogEntry[]> {
    const res = await secureFetch(`${API_BASE}/admin/dust-logs?limit=${limit}`);
    return handleResponse<DustLogEntry[]>(res);
  },

  async getAdminDustRules(): Promise<DustRulesConfig> {
    const res = await secureFetch(`${API_BASE}/admin/dust-rules`);
    return handleResponse<DustRulesConfig>(res);
  },

  async updateAdminDustRules(rules: DustRulesConfig): Promise<DustRulesConfig> {
    const res = await secureFetch(`${API_BASE}/admin/dust-rules`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(rules),
    });
    return handleResponse<DustRulesConfig>(res);
  },

  async resetAdminDustRules(): Promise<DustRulesConfig> {
    const res = await secureFetch(`${API_BASE}/admin/dust-rules/reset`, {
      method: 'POST',
    });
    return handleResponse<DustRulesConfig>(res);
  },

  // Health & Status
  async getHealth() {
    const res = await secureFetch(`${API_BASE}/health`);
    return handleResponse<{ status: string; service: string; version: string }>(res);
  },

  async getSystemStatus(): Promise<SystemStatusResponse> {
    const res = await secureFetch(`${API_BASE}/system/status`);
    return handleResponse<SystemStatusResponse>(res);
  },

  async getModelsStatus() {
    const res = await secureFetch(`${API_BASE}/models/status`);
    return handleResponse<{ status: string; models: any[] }>(res);
  },

  async getDatasetsStatus() {
    const res = await secureFetch(`${API_BASE}/datasets/status`);
    return handleResponse<{ status: string; datasets: any[] }>(res);
  },

  // Rooftop Analysis
  async analyzeRooftop(data: {
    total_area_sqft: number;
    roof_type: string;
    shading_condition: string;
    manual_usable_area_sqft?: number;
    panel_wattage_wp?: number;
    Surface_area?: number;
    Assumed_building_type?: string;
    Estimated_tilt?: number;
    Estimated_building_height?: number;
    Estimated_capacity_factor?: number;
  }) {
    const res = await secureFetch(`${API_BASE}/rooftop/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<any>(res);
  },

  async uploadRooftopImage(file: File): Promise<{ filename: string; image_url: string; file_size_kb: number; message: string }> {
    const formData = new FormData();
    formData.append('file', file);
    const res = await secureFetch(`${API_BASE}/rooftop/upload-image`, {
      method: 'POST',
      body: formData,
    });
    return handleResponse<{ filename: string; image_url: string; file_size_kb: number; message: string }>(res);
  },

  // Solar Recommendation
  async getSolarRecommendation(data: {
    monthly_units_kwh: number;
    total_roof_area_sqft: number;
    sanctioned_load_kw: number;
    division: string;
    roof_type?: string;
    shading_condition?: string;
    usable_roof_area_sqft?: number;
  }): Promise<SolarRecommendationResponse> {
    const res = await secureFetch(`${API_BASE}/solar/recommendation`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<SolarRecommendationResponse>(res);
  },

  // Full Assessment Submission
  async submitAssessment(data: any) {
    const res = await secureFetch(`${API_BASE}/solar/assessment`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<any>(res);
  },

  // Generation Prediction (ML 1)
  async predictGeneration(data: {
    system_capacity_kwp: number;
    division: string;
    tilt_degrees?: number;
    shading_factor?: number;
  }): Promise<GenerationPredictionResponse> {
    const res = await secureFetch(`${API_BASE}/generation/predict`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<GenerationPredictionResponse>(res);
  },

  // Dust Detection (ML 2)
  async checkDustReadiness(timeoutMs: number = 25000): Promise<DustReadinessResponse> {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await secureFetch(`${API_BASE}/dust/readiness`, {
        method: 'GET',
        signal: controller.signal,
      });
      const text = await res.text();
      const trimmed = text.trim().toLowerCase();
      if (
        [502, 503, 504].includes(res.status) ||
        trimmed.startsWith('<!doctype') ||
        trimmed.startsWith('<html')
      ) {
        return {
          status: 'starting',
          service: 'roofwise-core-api',
          ml2_loaded: false,
          core_ready: false,
          dust_reachable: null,
          failed_service: 'core',
          message: `Core API gateway is waking up or restarting (HTTP ${res.status}).`,
        };
      }
      if (!res.ok) {
        const failedLayer = res.status === 401 || res.status === 403 ? 'auth' : 'core';
        const hint =
          res.status === 404
            ? `Core API returned HTTP 404 at ${API_BASE}/dust/readiness (readiness endpoint not found).`
            : `Core API readiness check failed with HTTP ${res.status}.`;
        return {
          status: 'unavailable',
          service: 'roofwise-core-api',
          ml2_loaded: false,
          core_ready: false,
          dust_reachable: null,
          failed_service: failedLayer,
          message: hint,
        };
      }
      const parsed = JSON.parse(text) as DustReadinessResponse;
      if (!parsed || typeof parsed.status !== 'string' || typeof parsed.ml2_loaded !== 'boolean') {
        return {
          status: 'starting',
          service: 'roofwise-core-api',
          ml2_loaded: false,
          core_ready: false,
          dust_reachable: null,
          failed_service: 'core',
          message: 'Core API returned an incomplete readiness response.',
        };
      }
      return {
        ...parsed,
        core_ready: parsed.core_ready ?? true,
      };
    } catch (err: any) {
      const isTimeout = err?.name === 'AbortError';
      return {
        status: 'starting',
        service: 'roofwise-core-api',
        ml2_loaded: false,
        core_ready: false,
        dust_reachable: null,
        failed_service: 'core',
        message: isTimeout
          ? `Core API (${API_BASE}) timed out while waking up.`
          : `Core API (${API_BASE}) is unreachable or starting up.`,
      };
    } finally {
      window.clearTimeout(timer);
    }
  },

  async predictDust(
    file: File,
    timeoutMs: number = 135000,
    options?: { expectedGenerationKwh?: number; systemCapacityKwp?: number }
  ): Promise<DustPredictionResponse> {
    return api.predictDustImage(file, options, timeoutMs);
  },

  async predictDustImage(
    file: File,
    options?: { expectedGenerationKwh?: number; systemCapacityKwp?: number },
    timeoutMs: number = 135000
  ): Promise<DustPredictionResponse> {
    const formData = new FormData();
    formData.append('file', file);
    if (options?.expectedGenerationKwh !== undefined && !Number.isNaN(options.expectedGenerationKwh)) {
      formData.append('expected_generation_kwh', String(options.expectedGenerationKwh));
    }
    if (options?.systemCapacityKwp !== undefined && !Number.isNaN(options.systemCapacityKwp)) {
      formData.append('system_capacity_kwp', String(options.systemCapacityKwp));
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await secureFetch(`${API_BASE}/dust/predict-image`, {
        method: 'POST',
        body: formData,
        signal: controller.signal,
      });
      if (!res.ok) {
        const rawText = await res.text();
        const lower = rawText.trim().toLowerCase();
        if (
          [502, 503, 504].includes(res.status) ||
          lower.startsWith('<!doctype') ||
          lower.startsWith('<html')
        ) {
          throw new Error(
            'AI Engine Temporarily Unavailable. The inspection service is still initializing or busy. Please retry your analysis.'
          );
        }
        let detail = `Dust inspection failed (HTTP ${res.status}). Please retry your analysis.`;
        try {
          const errJson = JSON.parse(rawText);
          if (typeof errJson.detail === 'string' && errJson.detail.trim()) {
            detail = errJson.detail.trim();
          } else if (typeof errJson.message === 'string' && errJson.message.trim()) {
            detail = errJson.message.trim();
          }
        } catch {
          // Keep safe sanitized message
        }
        throw new Error(detail);
      }
      return (await res.json()) as DustPredictionResponse;
    } catch (err: any) {
      if (err?.name === 'AbortError' || err instanceof TypeError) {
        throw new Error(
          'AI Engine Temporarily Unavailable. Connection timed out while waking or analyzing. Please retry your analysis.'
        );
      }
      throw err;
    } finally {
      window.clearTimeout(timer);
    }
  },

  // Bill Analysis
  async analyzeBill(file: File, manualUnits?: number, manualBill?: number) {
    const formData = new FormData();
    formData.append('file', file);
    if (manualUnits) formData.append('manual_units_kwh', manualUnits.toString());
    if (manualBill) formData.append('manual_bill_bdt', manualBill.toString());
    const res = await secureFetch(`${API_BASE}/bill/analyze`, {
      method: 'POST',
      body: formData,
    });
    return handleResponse<any>(res);
  },

  // Battery Optimization
  async getBatteryRecommendation(data: {
    appliances: Array<{
      name: string;
      wattage: number;
      quantity: number;
      daily_usage_hours: number;
      is_critical: boolean;
    }>;
    required_backup_hours: number;
    battery_chemistry: string;
    custom_dod?: number;
    custom_inverter_eff?: number;
  }): Promise<BatteryOptimizationResponse> {
    const res = await secureFetch(`${API_BASE}/battery/recommendation`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<BatteryOptimizationResponse>(res);
  },
};
