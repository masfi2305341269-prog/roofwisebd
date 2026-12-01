import React from 'react';
import { CheckCircle2, AlertTriangle, Cpu, Loader2 } from 'lucide-react';

interface ModelStatusBadgeProps {
  status: string;
  isTrained?: boolean;
  loading?: boolean;
  label?: string;
}

export const ModelStatusBadge: React.FC<ModelStatusBadgeProps> = ({
  status,
  isTrained,
  loading = false,
  label,
}) => {
  if (loading) {
    return (
      <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-600 border border-slate-300">
        <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin text-slate-500" />
        {label || 'Checking Model Status...'}
      </span>
    );
  }

  const normalized = (status || '').toLowerCase();
  const isTrainedActive =
    Boolean(isTrained) ||
    normalized === 'active_trained' ||
    /\btrained\b.*\bactive\b/.test(normalized);
  const isPhysics = normalized.includes('physics');

  if (isTrainedActive) {
    return (
      <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300">
        <CheckCircle2 className="w-3.5 h-3.5 mr-1.5 text-emerald-600" />
        {label || 'Trained Model Active'}
      </span>
    );
  }

  if (isPhysics) {
    return (
      <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-blue-100 text-blue-800 border border-blue-300">
        <Cpu className="w-3.5 h-3.5 mr-1.5 text-blue-600" />
        {label || 'NASA POWER Physics Engine'}
      </span>
    );
  }

  return (
    <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-300">
      <AlertTriangle className="w-3.5 h-3.5 mr-1.5 text-amber-500" />
      {label || 'Model Weights Pending'}
    </span>
  );
};
