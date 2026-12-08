import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Users,
  ShieldCheck,
  Zap,
  FileText,
  UserCheck,
  UserX,
  TrendingUp,
  MapPin,
  AlertCircle,
  CheckCircle2,
  Lock,
  Download,
  ArrowRight,
  HardDrive,
  Activity,
  Sliders,
  RefreshCw,
  RotateCcw,
  LogOut
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { api, clearAdminPanelToken, getAdminPanelToken } from '../services/api';
import {
  AdminModelsArtifactsResponse,
  AdminStats,
  AdminUserItem,
  DustLogEntry,
  DustRulesConfig,
} from '../types';

interface AdminDashboardPageProps {
  onTokenLogout?: () => void;
}

export const AdminDashboardPage: React.FC<AdminDashboardPageProps> = ({ onTokenLogout }) => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [users, setUsers] = useState<AdminUserItem[]>([]);
  const [assessments, setAssessments] = useState<any[]>([]);
  const [artifactsData, setArtifactsData] = useState<AdminModelsArtifactsResponse | null>(null);
  const [dustLogs, setDustLogs] = useState<DustLogEntry[]>([]);
  const [rulesForm, setRulesForm] = useState<DustRulesConfig | null>(null);
  const [activeTab, setActiveTab] = useState<'artifacts' | 'logs' | 'rules' | 'users' | 'assessments'>('artifacts');
  const [loading, setLoading] = useState(true);
  const [savingRules, setSavingRules] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  const hasTokenAuth = Boolean(getAdminPanelToken());

  const fetchData = async () => {
    try {
      setLoading(true);
      const [statsData, usersData, assessmentsData, artifactsRes, logsRes, rulesRes] = await Promise.all([
        api.getAdminStats(),
        api.getAdminUsers(),
        api.getAdminAssessments(50),
        api.getAdminModelsArtifacts(),
        api.getAdminDustLogs(50),
        api.getAdminDustRules(),
      ]);
      setStats(statsData);
      setUsers(usersData);
      setAssessments(assessmentsData);
      setArtifactsData(artifactsRes);
      setDustLogs(logsRes);
      setRulesForm(rulesRes);
    } catch (err: any) {
      setActionErr(err.message || 'Failed to fetch administrator data.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleSaveRules = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rulesForm) return;
    setActionMsg(null);
    setActionErr(null);
    setSavingRules(true);
    try {
      const saved = await api.updateAdminDustRules(rulesForm);
      setRulesForm(saved);
      setActionMsg('Dust loss ranges and maintenance rules updated successfully.');
    } catch (err: any) {
      setActionErr(err.message || 'Failed to save dust maintenance rules.');
    } finally {
      setSavingRules(false);
    }
  };

  const handleResetRules = async () => {
    setActionMsg(null);
    setActionErr(null);
    setSavingRules(true);
    try {
      const defaults = await api.resetAdminDustRules();
      setRulesForm(defaults);
      setActionMsg('Dust loss ranges and maintenance rules restored to factory defaults.');
    } catch (err: any) {
      setActionErr(err.message || 'Failed to reset dust rules.');
    } finally {
      setSavingRules(false);
    }
  };

  const updateTierField = (
    tier: 'low' | 'medium' | 'heavy',
    field: 'label' | 'loss_pct_min' | 'loss_pct_max' | 'urgency' | 'summary' | 'maintenance_steps',
    value: any
  ) => {
    if (!rulesForm) return;
    setRulesForm({
      ...rulesForm,
      [tier]: {
        ...rulesForm[tier],
        [field]: value,
      },
    });
  };

  const handleToggleStatus = async (targetUser: AdminUserItem) => {
    setActionMsg(null);
    setActionErr(null);
    try {
      const res = await api.toggleUserStatus(targetUser.id, !targetUser.is_active);
      setActionMsg(res.message);
      // Refresh user list
      const updatedUsers = await api.getAdminUsers();
      setUsers(updatedUsers);
    } catch (err: any) {
      setActionErr(err.message || 'Status toggle failed.');
    }
  };

  const handleExportAssessmentsCSV = () => {
    if (assessments.length === 0) return;
    const headers = [
      'ID',
      'Date',
      'Type',
      'User_Email',
      'Division',
      'District',
      'Monthly_Units_kWh',
      'Capacity_kWp',
      'Inverter_AC_kW',
      'Panel_Count',
      'Monthly_Savings_BDT',
      'SREDA_Compliant'
    ];
    const rows = assessments.map(a => [
      a.id,
      new Date(a.created_at).toISOString().split('T')[0],
      a.is_guest ? 'Guest' : 'Registered',
      `"${a.user?.email || 'N/A'}"`,
      `"${a.division}"`,
      `"${a.district}"`,
      a.monthly_units_kwh,
      a.recommended_capacity_kwp,
      a.recommended_inverter_ac_kw,
      a.panel_count,
      Math.round(a.monthly_savings_bdt),
      a.sreda_compliant ? 'Yes' : 'No'
    ]);
    const csvContent = 'data:text/csv;charset=utf-8,' + [headers.join(','), ...rows.map(e => e.join(','))].join('\n');
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    link.setAttribute('download', `roofwise_admin_assessments_${new Date().toISOString().split('T')[0]}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const handleViewAssessment = async (record: any) => {
    try {
      const rec = await api.getSolarRecommendation({
        monthly_units_kwh: record.monthly_units_kwh,
        total_roof_area_sqft: 1200,
        sanctioned_load_kw: 3.0,
        division: record.division,
      });
      navigate('/recommendations', {
        state: {
          recommendation: rec,
          savedAssessment: record,
        },
      });
    } catch {
      navigate('/recommendations');
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      {/* Header Banner */}
      <div className="bg-slate-900 rounded-3xl p-6 sm:p-10 text-white shadow-xl border border-slate-800 flex flex-col md:flex-row items-start md:items-center justify-between gap-6">
        <div>
          <div className="inline-flex items-center px-3 py-1 rounded-full bg-amber-500/20 text-amber-400 text-xs font-bold uppercase tracking-wider mb-3 border border-amber-500/30">
            <ShieldCheck className="w-3.5 h-3.5 mr-1.5" />
            <span>Administrative Control Center</span>
          </div>
          <h1 className="text-3xl sm:text-4xl font-black tracking-tight">System Administration</h1>
          <p className="mt-2 text-sm text-slate-400 max-w-2xl">
            Live overview of registered users, solar assessments, role assignments, and system-wide energy metrics.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={fetchData}
            disabled={loading}
            className="inline-flex items-center px-3 py-2 rounded-xl text-xs font-bold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition-colors cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
          <div className="flex items-center space-x-2 text-xs text-slate-400 bg-slate-800/80 px-4 py-2 rounded-xl border border-slate-700">
            <Lock className="w-4 h-4 text-amber-400" />
            <span>
              {user?.email ? (
                <>Logged in as: <strong className="text-white">{user.email}</strong></>
              ) : (
                <strong className="text-amber-300">Admin Token Session</strong>
              )}
            </span>
          </div>
          {hasTokenAuth && onTokenLogout && (
            <button
              type="button"
              onClick={() => {
                clearAdminPanelToken();
                onTokenLogout();
              }}
              className="inline-flex items-center px-3 py-2 rounded-xl text-xs font-bold bg-rose-950/70 hover:bg-rose-900 text-rose-200 border border-rose-800 transition-colors cursor-pointer"
            >
              <LogOut className="w-3.5 h-3.5 mr-1.5" />
              <span>Lock Portal</span>
            </button>
          )}
        </div>
      </div>

      {actionMsg && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 flex items-center space-x-2 text-emerald-800 text-sm">
          <CheckCircle2 className="w-5 h-5 text-emerald-600 flex-shrink-0" />
          <span>{actionMsg}</span>
        </div>
      )}

      {actionErr && (
        <div className="rounded-xl bg-rose-50 border border-rose-200 p-4 flex items-center space-x-2 text-rose-700 text-sm">
          <AlertCircle className="w-5 h-5 text-rose-500 flex-shrink-0" />
          <span>{actionErr}</span>
        </div>
      )}

      {/* KPI Summary Cards */}
      {stats && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
          <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-200 flex items-center space-x-4">
            <div className="w-12 h-12 rounded-xl bg-indigo-50 text-indigo-700 flex items-center justify-center">
              <Users className="w-6 h-6" />
            </div>
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Total Users</p>
              <p className="text-2xl font-black text-slate-900 mt-0.5">
                {stats.total_users} <span className="text-xs font-normal text-slate-400">({stats.active_users} active)</span>
              </p>
            </div>
          </div>

          <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-200 flex items-center space-x-4">
            <div className="w-12 h-12 rounded-xl bg-forest-50 text-forest-800 flex items-center justify-center">
              <FileText className="w-6 h-6" />
            </div>
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Assessments</p>
              <p className="text-2xl font-black text-slate-900 mt-0.5">
                {stats.total_assessments} <span className="text-xs font-normal text-slate-400">({stats.guest_assessments} guest)</span>
              </p>
            </div>
          </div>

          <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-200 flex items-center space-x-4">
            <div className="w-12 h-12 rounded-xl bg-solar-50 text-solar-700 flex items-center justify-center">
              <Zap className="w-6 h-6" />
            </div>
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Total Sized</p>
              <p className="text-2xl font-black text-slate-900 mt-0.5">{stats.total_capacity_kwp} kWp</p>
            </div>
          </div>

          <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-200 flex items-center space-x-4">
            <div className="w-12 h-12 rounded-xl bg-emerald-50 text-emerald-700 flex items-center justify-center">
              <TrendingUp className="w-6 h-6" />
            </div>
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Est. Savings</p>
              <p className="text-2xl font-black text-emerald-700 mt-0.5">৳ {Math.round(stats.total_monthly_savings_bdt).toLocaleString()}</p>
            </div>
          </div>
        </div>
      )}

      {/* Tabs Control */}
      <div className="flex overflow-x-auto border-b border-slate-200 space-x-6">
        <button
          onClick={() => setActiveTab('artifacts')}
          data-testid="admin-tab-artifacts"
          className={`pb-3 font-bold text-sm border-b-2 transition-all cursor-pointer whitespace-nowrap inline-flex items-center space-x-1.5 ${
            activeTab === 'artifacts'
              ? 'border-forest-900 text-forest-950'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <HardDrive className="w-4 h-4" />
          <span>Model & R2 Artifacts ({artifactsData?.artifacts.length ?? 0})</span>
        </button>
        <button
          onClick={() => setActiveTab('logs')}
          data-testid="admin-tab-logs"
          className={`pb-3 font-bold text-sm border-b-2 transition-all cursor-pointer whitespace-nowrap inline-flex items-center space-x-1.5 ${
            activeTab === 'logs'
              ? 'border-forest-900 text-forest-950'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <Activity className="w-4 h-4" />
          <span>Dust & Prediction Logs ({dustLogs.length})</span>
        </button>
        <button
          onClick={() => setActiveTab('rules')}
          data-testid="admin-tab-rules"
          className={`pb-3 font-bold text-sm border-b-2 transition-all cursor-pointer whitespace-nowrap inline-flex items-center space-x-1.5 ${
            activeTab === 'rules'
              ? 'border-forest-900 text-forest-950'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <Sliders className="w-4 h-4" />
          <span>Loss & Maintenance Rules</span>
        </button>
        <button
          onClick={() => setActiveTab('users')}
          className={`pb-3 font-bold text-sm border-b-2 transition-all cursor-pointer whitespace-nowrap ${
            activeTab === 'users'
              ? 'border-forest-900 text-forest-950'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          User Accounts ({users.length})
        </button>
        <button
          onClick={() => setActiveTab('assessments')}
          className={`pb-3 font-bold text-sm border-b-2 transition-all cursor-pointer whitespace-nowrap ${
            activeTab === 'assessments'
              ? 'border-forest-900 text-forest-950'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          All Solar Assessments ({assessments.length})
        </button>
      </div>

      {/* Tab: Model & R2 Artifacts Status */}
      {activeTab === 'artifacts' && artifactsData && (
        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-5 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-slate-900">ML1 / ML2 / ML3 Weights & R2 Configuration</h2>
              <p className="text-xs text-slate-500">
                Service Role: <strong>{artifactsData.service_role}</strong> • R2 Base URL:{' '}
                <strong>{artifactsData.model_base_url_configured ? 'Configured' : 'Not set'}</strong>
                {artifactsData.dust_microservice_configured && (
                  <>
                    {' '}• Remote Dust Service:{' '}
                    <strong>
                      {artifactsData.dust_microservice_reachable ? 'Online' : 'Offline/Waking'}
                    </strong>
                  </>
                )}
              </p>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100">
                  <th className="py-3.5 px-6">Model</th>
                  <th className="py-3.5 px-6">Artifact File</th>
                  <th className="py-3.5 px-6">Loaded</th>
                  <th className="py-3.5 px-6">Local Disk / Size</th>
                  <th className="py-3.5 px-6">R2 URL Env</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {artifactsData.artifacts.map((art) => (
                  <tr key={art.artifact_name} className="hover:bg-slate-50/80 transition-colors">
                    <td className="py-4 px-6 font-bold text-forest-900">{art.model_group}</td>
                    <td className="py-4 px-6">
                      <div className="font-semibold text-slate-900">{art.artifact_name}</div>
                      <div className="text-xs text-slate-400 font-mono">{art.local_path}</div>
                      {art.notes && <div className="text-[11px] text-slate-500 mt-0.5">{art.notes}</div>}
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap">
                      {art.loaded ? (
                        <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800">
                          Loaded
                        </span>
                      ) : (
                        <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800">
                          Not Loaded
                        </span>
                      )}
                    </td>
                    <td className="py-4 px-6 text-xs whitespace-nowrap text-slate-700">
                      {art.local_exists ? (
                        <span className="font-semibold text-emerald-700">
                          Present ({art.file_size_mb != null ? `${art.file_size_mb} MB` : 'OK'})
                        </span>
                      ) : (
                        <span className="text-slate-500">Remote / Missing Locally</span>
                      )}
                    </td>
                    <td className="py-4 px-6 text-xs whitespace-nowrap">
                      <span
                        className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold ${
                          art.r2_url_configured ? 'bg-blue-50 text-blue-800' : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {art.r2_url_configured ? 'Configured' : 'Local Only'} ({art.r2_env_var})
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab: Dust & Prediction Logs */}
      {activeTab === 'logs' && (
        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-5 border-b border-slate-100">
            <h2 className="text-base font-bold text-slate-900">Recent Dust Inspection Logs</h2>
            <p className="text-xs text-slate-500">Latest solar panel image gatekeeper checks, soiling tiers, and estimated loss outputs.</p>
          </div>
          {dustLogs.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              No image dust inspections recorded yet. Upload a panel image on the Dust Detection page to populate logs.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100">
                    <th className="py-3.5 px-6">Time</th>
                    <th className="py-3.5 px-6">Image</th>
                    <th className="py-3.5 px-6">Gatekeeper</th>
                    <th className="py-3.5 px-6">Dust Level</th>
                    <th className="py-3.5 px-6">Confidence</th>
                    <th className="py-3.5 px-6">Est. Power Loss</th>
                    <th className="py-3.5 px-6">Status / Notes</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-sm">
                  {dustLogs.map((log, i) => (
                    <tr key={log.id ?? `${log.created_at}-${i}`} className="hover:bg-slate-50/80">
                      <td className="py-3.5 px-6 text-xs text-slate-500 whitespace-nowrap">
                        {new Date(log.created_at).toLocaleString()}
                      </td>
                      <td className="py-3.5 px-6 font-medium text-slate-900 max-w-[180px] truncate">{log.filename}</td>
                      <td className="py-3.5 px-6 text-xs whitespace-nowrap">
                        {log.is_solar_panel ? (
                          <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-semibold">
                            Solar ({log.gatekeeper_confidence != null ? `${(log.gatekeeper_confidence * 100).toFixed(0)}%` : 'OK'})
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 font-semibold">
                            Non-Solar ({log.gatekeeper_confidence != null ? `${(log.gatekeeper_confidence * 100).toFixed(0)}%` : 'Blocked'})
                          </span>
                        )}
                      </td>
                      <td className="py-3.5 px-6 whitespace-nowrap">
                        {log.dust_level ? (
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-xs font-bold uppercase ${
                              log.dust_level === 'heavy'
                                ? 'bg-rose-100 text-rose-800'
                                : log.dust_level === 'medium'
                                ? 'bg-amber-100 text-amber-800'
                                : 'bg-emerald-100 text-emerald-800'
                            }`}
                          >
                            {log.dust_level}
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400">{log.classification}</span>
                        )}
                      </td>
                      <td className="py-3.5 px-6 font-bold text-slate-800 whitespace-nowrap">
                        {log.confidence != null ? `${(log.confidence * 100).toFixed(1)}%` : '—'}
                      </td>
                      <td className="py-3.5 px-6 text-xs text-slate-700 whitespace-nowrap">
                        {log.estimated_loss_pct_min != null && log.estimated_loss_pct_max != null
                          ? `~${log.estimated_loss_pct_min}%–${log.estimated_loss_pct_max}%`
                          : 'Not Estimated'}
                        {log.estimated_energy_loss_summary && (
                          <div className="text-[11px] text-amber-800 truncate max-w-[220px]">
                            {log.estimated_energy_loss_summary}
                          </div>
                        )}
                      </td>
                      <td className="py-3.5 px-6 text-xs text-slate-600 max-w-[260px]">
                        <div className="font-medium text-slate-800">{log.urgency || log.classification}</div>
                        {log.notes && <div className="text-[11px] text-slate-500 truncate">{log.notes}</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Tab: Loss & Maintenance Rules Configurator */}
      {activeTab === 'rules' && rulesForm && (
        <form onSubmit={handleSaveRules} className="space-y-6">
          <div className="bg-white rounded-2xl shadow-sm border border-slate-200 p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-bold text-slate-900">Dust Severity Loss % & Maintenance Rules</h2>
              <p className="text-xs text-slate-500">
                Configure estimated power loss percentages and maintenance guidance returned by ML2 image inspections.
                {rulesForm.updated_at && ` Last updated: ${new Date(rulesForm.updated_at).toLocaleString()}`}
              </p>
            </div>
            <div className="flex items-center space-x-3">
              <button
                type="button"
                onClick={handleResetRules}
                disabled={savingRules}
                className="inline-flex items-center px-3.5 py-2 rounded-xl text-xs font-bold bg-slate-100 hover:bg-slate-200 text-slate-700 transition-colors cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5 mr-1.5" />
                <span>Reset Defaults</span>
              </button>
              <button
                type="submit"
                disabled={savingRules}
                data-testid="save-dust-rules-btn"
                className="inline-flex items-center px-5 py-2 rounded-xl text-xs font-bold bg-forest-900 hover:bg-forest-800 text-white transition-colors cursor-pointer disabled:opacity-50"
              >
                <span>{savingRules ? 'Saving...' : 'Save Rules'}</span>
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {(['low', 'medium', 'heavy'] as const).map((tier) => {
              const cfg = rulesForm[tier];
              return (
                <div key={tier} className="bg-white rounded-2xl shadow-sm border border-slate-200 p-5 space-y-4">
                  <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-xs font-extrabold uppercase tracking-wider ${
                        tier === 'heavy'
                          ? 'bg-rose-100 text-rose-800'
                          : tier === 'medium'
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-emerald-100 text-emerald-800'
                      }`}
                    >
                      {tier} Tier
                    </span>
                    <input
                      type="text"
                      value={cfg.label}
                      onChange={(e) => updateTierField(tier, 'label', e.target.value)}
                      className="text-xs font-bold text-right border border-slate-200 rounded-lg px-2 py-1 text-slate-800 w-40"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[11px] font-bold text-slate-500 mb-1">Min Loss (%)</label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="100"
                        value={cfg.loss_pct_min}
                        onChange={(e) => updateTierField(tier, 'loss_pct_min', Number(e.target.value))}
                        data-testid={`rule-${tier}-min`}
                        className="w-full px-3 py-1.5 text-sm border border-slate-300 rounded-lg"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-bold text-slate-500 mb-1">Max Loss (%)</label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="100"
                        value={cfg.loss_pct_max}
                        onChange={(e) => updateTierField(tier, 'loss_pct_max', Number(e.target.value))}
                        data-testid={`rule-${tier}-max`}
                        className="w-full px-3 py-1.5 text-sm border border-slate-300 rounded-lg"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-500 mb-1">Urgency Label</label>
                    <input
                      type="text"
                      value={cfg.urgency}
                      onChange={(e) => updateTierField(tier, 'urgency', e.target.value)}
                      className="w-full px-3 py-1.5 text-xs border border-slate-300 rounded-lg"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-500 mb-1">Estimated Loss Summary</label>
                    <input
                      type="text"
                      value={cfg.summary}
                      onChange={(e) => updateTierField(tier, 'summary', e.target.value)}
                      className="w-full px-3 py-1.5 text-xs border border-slate-300 rounded-lg"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-500 mb-1">
                      Maintenance Steps (one per line)
                    </label>
                    <textarea
                      rows={5}
                      value={cfg.maintenance_steps.join('\n')}
                      onChange={(e) =>
                        updateTierField(
                          tier,
                          'maintenance_steps',
                          e.target.value.split('\n')
                        )
                      }
                      className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg leading-relaxed"
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </form>
      )}

      {/* Tab 1: User Management Table */}
      {activeTab === 'users' && (
        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100">
                  <th className="py-3.5 px-6">User</th>
                  <th className="py-3.5 px-6">Role</th>
                  <th className="py-3.5 px-6">Contact</th>
                  <th className="py-3.5 px-6">Assessments</th>
                  <th className="py-3.5 px-6">Status</th>
                  <th className="py-3.5 px-6">Joined</th>
                  <th className="py-3.5 px-6 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {users.map((u) => (
                  <tr key={u.id} className="hover:bg-slate-50/80 transition-colors">
                    <td className="py-4 px-6 font-semibold text-slate-900 whitespace-nowrap">
                      <div>
                        <span>{u.full_name}</span>
                        <span className="text-xs text-slate-400 block">{u.email}</span>
                      </div>
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap">
                      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider ${
                        u.role === 'admin' ? 'bg-amber-100 text-amber-800' : 'bg-slate-100 text-slate-700'
                      }`}>
                        {u.role}
                      </span>
                    </td>
                    <td className="py-4 px-6 text-slate-600 text-xs whitespace-nowrap">
                      <div>{u.phone || '—'}</div>
                      <div className="text-slate-400">{u.address || '—'}</div>
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap font-bold text-slate-700">
                      {u.assessment_count}
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap">
                      {u.is_active ? (
                        <span className="inline-flex items-center text-xs font-semibold text-emerald-700">
                          <UserCheck className="w-3.5 h-3.5 mr-1" />
                          Active
                        </span>
                      ) : (
                        <span className="inline-flex items-center text-xs font-semibold text-rose-600">
                          <UserX className="w-3.5 h-3.5 mr-1" />
                          Deactivated
                        </span>
                      )}
                    </td>
                    <td className="py-4 px-6 text-slate-400 text-xs whitespace-nowrap">
                      {new Date(u.created_at).toLocaleDateString()}
                    </td>
                    <td className="py-4 px-6 text-right whitespace-nowrap">
                      {u.id === user?.id ? (
                        <span className="text-xs text-slate-400 italic">Current Session</span>
                      ) : (
                        <button
                          onClick={() => handleToggleStatus(u)}
                          className={`text-xs font-bold px-3 py-1.5 rounded-lg transition-colors cursor-pointer ${
                            u.is_active
                              ? 'text-rose-700 bg-rose-50 hover:bg-rose-100'
                              : 'text-emerald-700 bg-emerald-50 hover:bg-emerald-100'
                          }`}
                        >
                          {u.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 2: System Assessments Table */}
      {activeTab === 'assessments' && (
        <div className="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="p-5 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900">Platform Solar Assessments</h2>
              <p className="text-xs text-slate-500">All assessments recorded across residential users and guest evaluations.</p>
            </div>
            {assessments.length > 0 && (
              <button
                type="button"
                onClick={handleExportAssessmentsCSV}
                className="inline-flex items-center px-3.5 py-1.5 rounded-xl text-xs font-bold bg-slate-100 text-slate-700 hover:bg-slate-200 transition-colors cursor-pointer"
              >
                <Download className="w-3.5 h-3.5 mr-1.5 text-slate-500" />
                <span>Export CSV ({assessments.length})</span>
              </button>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100">
                  <th className="py-3.5 px-6">ID & Date</th>
                  <th className="py-3.5 px-6">Account</th>
                  <th className="py-3.5 px-6">Location</th>
                  <th className="py-3.5 px-6">Consumption</th>
                  <th className="py-3.5 px-6">Capacity</th>
                  <th className="py-3.5 px-6">Monthly Savings</th>
                  <th className="py-3.5 px-6">SREDA Status</th>
                  <th className="py-3.5 px-6 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {assessments.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/80 transition-colors">
                    <td className="py-4 px-6 text-slate-600 whitespace-nowrap">
                      <div className="font-bold text-slate-900">#{a.id}</div>
                      <div className="text-xs text-slate-400">{new Date(a.created_at).toLocaleDateString()}</div>
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap">
                      {a.is_guest ? (
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-600">
                          Guest Assessment
                        </span>
                      ) : (
                        <div>
                          <span className="font-semibold text-slate-900">{a.user?.full_name}</span>
                          <span className="text-xs text-slate-400 block">{a.user?.email}</span>
                        </div>
                      )}
                    </td>
                    <td className="py-4 px-6 text-slate-800 whitespace-nowrap">
                      <div className="flex items-center text-xs">
                        <MapPin className="w-3.5 h-3.5 mr-1 text-slate-400" />
                        <span>{a.district}, {a.division}</span>
                      </div>
                    </td>
                    <td className="py-4 px-6 text-slate-700 whitespace-nowrap">
                      <span className="font-bold">{a.monthly_units_kwh}</span> kWh
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap font-bold text-forest-900">
                      {a.recommended_capacity_kwp} kWp
                      <span className="text-xs text-slate-400 block font-normal">{a.panel_count} panels ({a.recommended_inverter_ac_kw} kW AC)</span>
                    </td>
                    <td className="py-4 px-6 font-bold text-emerald-700 whitespace-nowrap">
                      ৳ {Math.round(a.monthly_savings_bdt).toLocaleString()}
                    </td>
                    <td className="py-4 px-6 whitespace-nowrap">
                      {a.sreda_compliant ? (
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800">
                          Compliant
                        </span>
                      ) : (
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800">
                          Exceeds Load
                        </span>
                      )}
                    </td>
                    <td className="py-4 px-6 text-right whitespace-nowrap">
                      <button
                        onClick={() => handleViewAssessment(a)}
                        className="inline-flex items-center text-xs font-bold text-forest-800 hover:text-forest-950 hover:underline cursor-pointer"
                      >
                        <span>View Report</span>
                        <ArrowRight className="w-3.5 h-3.5 ml-1" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
