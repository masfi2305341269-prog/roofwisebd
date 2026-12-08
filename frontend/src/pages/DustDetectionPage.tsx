import React, { useState, useRef, useEffect, useCallback } from 'react';
import {
  UploadCloud,
  CheckCircle2,
  AlertTriangle,
  Cpu,
  Info,
  Sparkles,
  Droplets,
  Trash2,
  Loader2,
  RefreshCw,
  Image as ImageIcon,
  ShieldCheck,
  Zap,
  Wrench
} from 'lucide-react';
import { api } from '../services/api';
import { DustPredictionResponse } from '../types';
import { ModelStatusBadge } from '../components/common/ModelStatusBadge';
import { DemoBadge } from '../components/common/DemoBadge';

const ALLOWED_EXTENSIONS = new Set([
  '.jpg',
  '.jpeg',
  '.jfif',
  '.png',
  '.webp',
  '.bmp',
  '.gif',
  '.tif',
  '.tiff',
  '.avif',
  '.heic',
  '.heif',
]);

const ALLOWED_MIME_TYPES = new Set([
  'image/jpeg',
  'image/jpg',
  'image/png',
  'image/webp',
  'image/bmp',
  'image/x-ms-bmp',
  'image/gif',
  'image/tiff',
  'image/avif',
  'image/heic',
  'image/heif',
]);

const DISALLOWED_MIME_PREFIXES = ['application/pdf', 'text/', 'application/zip', 'application/x-msdownload'];

const SERVER_ONLY_PREVIEW_EXTS = new Set(['.heic', '.heif', '.tif', '.tiff']);
const MAX_IMAGE_SIZE_BYTES = 15 * 1024 * 1024; // 15 MB
const READINESS_POLL_INTERVAL_MS = 5000;
const MAX_INIT_WINDOW_MS = 180000;

export const SUPPORTED_FORMATS_LABEL = 'JPG, JPEG, PNG, WEBP, BMP, GIF, TIFF, AVIF, HEIC/HEIF';

export type EngineReadinessState = 'initializing' | 'ready' | 'unavailable';

export function validatePanelImageFile(file: File | null | undefined): string | null {
  if (!file) {
    return 'No image file was provided.';
  }
  const lowerName = (file.name || '').toLowerCase();
  const dotIdx = lowerName.lastIndexOf('.');
  const ext = dotIdx >= 0 ? lowerName.slice(dotIdx) : '';
  const mime = (file.type || '').toLowerCase();

  if (mime && DISALLOWED_MIME_PREFIXES.some((prefix) => mime.startsWith(prefix))) {
    return `Unsupported file type. Accepted image formats: ${SUPPORTED_FORMATS_LABEL}.`;
  }

  const hasValidExt = ALLOWED_EXTENSIONS.has(ext);
  const hasValidMime = mime ? ALLOWED_MIME_TYPES.has(mime) : false;

  if (!hasValidExt && !hasValidMime) {
    return `Unsupported file format. Accepted image formats: ${SUPPORTED_FORMATS_LABEL}.`;
  }
  if (mime && !ALLOWED_MIME_TYPES.has(mime) && mime !== 'application/octet-stream') {
    return `Unsupported file format (${file.type}). Accepted image formats: ${SUPPORTED_FORMATS_LABEL}.`;
  }
  if (file.size <= 0) {
    return 'The selected image file is empty.';
  }
  if (file.size > MAX_IMAGE_SIZE_BYTES) {
    return 'Image file exceeds the 15 MB maximum limit. Please upload a smaller image.';
  }
  return null;
}

export const DustDetectionPage: React.FC = () => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewUnsupportedInBrowser, setPreviewUnsupportedInBrowser] = useState<boolean>(false);
  const [isDragging, setIsDragging] = useState<boolean>(false);
  const [analyzing, setAnalyzing] = useState<boolean>(false);
  const [result, setResult] = useState<DustPredictionResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [systemCapacityInput, setSystemCapacityInput] = useState<string>('');
  const [expectedGenInput, setExpectedGenInput] = useState<string>('');

  const [engineState, setEngineState] = useState<EngineReadinessState>('initializing');
  const [readinessLabel, setReadinessLabel] = useState<string>('Starting AI Engine...');
  const [readinessDetail, setReadinessDetail] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef<number>(0);
  const pollTimerRef = useRef<number | null>(null);
  const pollInFlightSessionRef = useRef<number | null>(null);
  const pollSessionRef = useRef<number>(0);
  const mountedRef = useRef<boolean>(true);

  const stopPolling = useCallback(() => {
    pollSessionRef.current += 1;
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const startWakeupPolling = useCallback(() => {
    stopPolling();
    const sessionId = ++pollSessionRef.current;
    const deadline = Date.now() + MAX_INIT_WINDOW_MS;
    setEngineState('initializing');
    setReadinessLabel('Starting AI Engine...');
    setReadinessDetail(null);

    const runCheck = async () => {
      if (
        !mountedRef.current ||
        sessionId !== pollSessionRef.current ||
        pollInFlightSessionRef.current === sessionId
      ) {
        return;
      }
      pollInFlightSessionRef.current = sessionId;
      try {
        const res = await api.checkDustReadiness();
        if (!mountedRef.current || sessionId !== pollSessionRef.current) return;

        const isCoreReady = res.core_ready !== false;
        const isDustAndMl2Ready = res.status === 'ready' && res.ml2_loaded === true;

        if (isCoreReady && isDustAndMl2Ready) {
          setEngineState('ready');
          setReadinessLabel('AI Engine Ready');
          setReadinessDetail(null);
          setErrorMsg((prev) =>
            prev && prev.toLowerCase().includes('readiness') ? null : prev
          );
          stopPolling();
          return;
        }

        if (res.failed_service === 'auth') {
          setReadinessDetail('Service authorization check failed. Please try again shortly.');
        } else {
          setReadinessDetail(null);
        }
      } catch {
        if (!mountedRef.current || sessionId !== pollSessionRef.current) return;
      } finally {
        if (pollInFlightSessionRef.current === sessionId) {
          pollInFlightSessionRef.current = null;
        }
      }

      if (!mountedRef.current || sessionId !== pollSessionRef.current) return;

      // Never permanently mark unavailable on a single failure; keep polling every 5s up to 180s.
      if (Date.now() < deadline) {
        setEngineState('initializing');
        setReadinessLabel('AI Engine Initializing...');
        pollTimerRef.current = window.setTimeout(runCheck, READINESS_POLL_INTERVAL_MS);
      } else {
        setEngineState('unavailable');
        setReadinessLabel('AI Engine Temporarily Unavailable');
        stopPolling();
      }
    };

    runCheck();
  }, [stopPolling]);

  useEffect(() => {
    mountedRef.current = true;
    startWakeupPolling();
    return () => {
      mountedRef.current = false;
      stopPolling();
    };
  }, [startWakeupPolling, stopPolling]);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  const handleSelectedFile = (file: File | null | undefined) => {
    if (!file) return;
    const validationError = validatePanelImageFile(file);
    if (validationError) {
      setErrorMsg(validationError);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      return;
    }

    const lowerName = (file.name || '').toLowerCase();
    const dotIdx = lowerName.lastIndexOf('.');
    const ext = dotIdx >= 0 ? lowerName.slice(dotIdx) : '';

    setSelectedFile(file);
    setPreviewUrl(URL.createObjectURL(file));
    setPreviewUnsupportedInBrowser(SERVER_ONLY_PREVIEW_EXTS.has(ext));
    setResult(null);
    setErrorMsg(null);
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    handleSelectedFile(file);
  };

  const handleDragEnter = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current += 1;
    setIsDragging(true);
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = 'copy';
    }
    if (!isDragging) {
      setIsDragging(true);
    }
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setIsDragging(false);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current = 0;
    setIsDragging(false);
    const droppedFile = e.dataTransfer?.files?.[0];
    if (!droppedFile) {
      setErrorMsg(`No valid image file detected in drop. Accepted formats: ${SUPPORTED_FORMATS_LABEL}.`);
      return;
    }
    handleSelectedFile(droppedFile);
  };

  const handleClear = () => {
    setSelectedFile(null);
    setPreviewUrl(null);
    setPreviewUnsupportedInBrowser(false);
    setResult(null);
    setErrorMsg(null);
    setIsDragging(false);
    dragDepthRef.current = 0;
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleAnalyze = async () => {
    if (!selectedFile || engineState !== 'ready' || analyzing) return;
    setAnalyzing(true);
    setErrorMsg(null);
    try {
      const capNum = systemCapacityInput.trim() ? Number(systemCapacityInput) : undefined;
      const expNum = expectedGenInput.trim() ? Number(expectedGenInput) : undefined;
      if (capNum !== undefined && (Number.isNaN(capNum) || capNum < 0)) {
        setErrorMsg('System capacity (kWp) must be a valid non-negative number.');
        setAnalyzing(false);
        return;
      }
      if (expNum !== undefined && (Number.isNaN(expNum) || expNum < 0)) {
        setErrorMsg('Expected generation (kWh) must be a valid non-negative number.');
        setAnalyzing(false);
        return;
      }
      const res = await api.predictDustImage(selectedFile, {
        systemCapacityKwp: capNum,
        expectedGenerationKwh: expNum,
      });
      setResult(res);
    } catch (err: any) {
      const msg = err?.message || 'Image analysis failed. Please check the image file and try again.';
      const isTransientWakeError =
        msg.toLowerCase().includes('temporarily unavailable') ||
        msg.toLowerCase().includes('initializing');
      if (isTransientWakeError) {
        setErrorMsg('AI Engine Temporarily Unavailable. Please retry your analysis once readiness completes.');
        startWakeupPolling();
      } else {
        setErrorMsg(msg);
      }
    } finally {
      setAnalyzing(false);
    }
  };

  const canAnalyze = Boolean(selectedFile) && engineState === 'ready' && !analyzing;

  return (
    <div
      className="min-h-screen bg-slate-50 py-10"
      onDragOver={(e) => {
        e.preventDefault();
      }}
      onDrop={(e) => {
        e.preventDefault();
      }}
    >
      <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Header */}
        <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 mb-6">
          <div>
            <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full bg-forest-100 text-forest-900 text-xs font-semibold mb-2">
              <Cpu className="w-4 h-4 text-solar-500" />
              <span>Machine Learning 2 — Gatekeeper + EfficientNetB0</span>
            </div>
            <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">
              Solar Panel Dust Detection AI
            </h1>
            <p className="text-slate-600 text-sm mt-1">
              Classify panel cleanliness (Clean vs Dusty) to prevent energy harvest loss from atmospheric dust in Bangladesh.
            </p>
          </div>

          <div className="flex items-center space-x-2">
            {result && <ModelStatusBadge status={result.model_status} />}
          </div>
        </div>

        {/* Automatic AI Engine Wake-up & Readiness Banner */}
        <div
          data-testid="ai-readiness-banner"
          className={`mb-6 p-4 rounded-2xl border flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
            engineState === 'ready'
              ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
              : engineState === 'unavailable'
              ? 'bg-amber-50 border-amber-200 text-amber-900'
              : 'bg-blue-50 border-blue-200 text-blue-900'
          }`}
        >
          <div className="flex items-center space-x-3">
            {engineState === 'ready' ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
            ) : engineState === 'unavailable' ? (
              <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
            ) : (
              <Loader2 className="w-5 h-5 text-blue-600 animate-spin shrink-0" />
            )}
            <div>
              <p className="text-sm font-bold" data-testid="ai-readiness-status">
                {readinessLabel}
              </p>
              {engineState !== 'ready' && (
                <p className="text-xs opacity-85" data-testid="ai-readiness-detail">
                  {engineState === 'unavailable'
                    ? readinessDetail ||
                      'The AI inspection service did not finish starting in time. Your selected image is preserved — click Retry to reconnect.'
                    : 'Waking the solar inspection service. You may select and preview an image while initialization completes.'}
                </p>
              )}
            </div>
          </div>

          {engineState === 'unavailable' && (
            <button
              type="button"
              onClick={startWakeupPolling}
              data-testid="retry-wakeup-btn"
              className="inline-flex items-center justify-center px-4 py-2 rounded-xl text-xs font-bold bg-amber-600 hover:bg-amber-700 text-white transition-colors shrink-0"
            >
              <RefreshCw className="w-3.5 h-3.5 mr-1.5" />
              Retry
            </button>
          )}
        </div>

        {/* Upload Card */}
        <div
          className="bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-xs mb-8"
          onDragEnter={handleDragEnter}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          <input
            ref={fileInputRef}
            type="file"
            id="dust-panel-upload"
            accept=".jpg,.jpeg,.jfif,.png,.webp,.bmp,.gif,.tif,.tiff,.avif,.heic,.heif,image/*"
            onChange={handleFileChange}
            className="hidden"
          />

          {!previewUrl ? (
            <div
              data-testid="dust-dropzone"
              className={`border-2 border-dashed rounded-2xl p-10 text-center transition-colors ${
                isDragging
                  ? 'border-forest-700 bg-forest-50 ring-2 ring-forest-600/20'
                  : 'border-slate-300 hover:border-forest-600 hover:bg-forest-50/30'
              }`}
            >
              <label htmlFor="dust-panel-upload" className="cursor-pointer block space-y-3">
                <div className="w-16 h-16 mx-auto rounded-2xl bg-forest-50 text-forest-800 flex items-center justify-center shadow-xs">
                  <UploadCloud className="w-8 h-8 text-forest-700" />
                </div>
                <div>
                  <span className="font-bold text-slate-900 text-base">
                    {isDragging ? 'Drop Solar Panel Photo Here' : 'Upload Solar Panel Photo'}
                  </span>
                  <p className="text-xs text-slate-600 mt-1">
                    Drag and drop an image here, or{' '}
                    <span className="font-semibold text-forest-700 underline">browse files</span>
                  </p>
                  <p className="text-[11px] text-slate-500 mt-2">
                    Supported formats: {SUPPORTED_FORMATS_LABEL} • Max size: 15 MB
                  </p>
                </div>
              </label>
            </div>
          ) : (
            <div className="space-y-6">
              <div
                data-testid="dust-preview-container"
                className={`relative rounded-2xl overflow-hidden border bg-slate-950 max-h-96 flex items-center justify-center transition-colors ${
                  isDragging ? 'border-forest-500 ring-2 ring-forest-500/40' : 'border-slate-200'
                }`}
              >
                {!previewUnsupportedInBrowser ? (
                  <img
                    src={previewUrl}
                    alt="Solar Panel Upload"
                    onLoad={() => setPreviewUnsupportedInBrowser(false)}
                    onError={() => setPreviewUnsupportedInBrowser(true)}
                    className="max-h-96 w-auto object-contain"
                  />
                ) : (
                  <div
                    data-testid="dust-filename-preview-fallback"
                    className="py-12 px-6 text-center text-slate-200 space-y-2"
                  >
                    <ImageIcon className="w-12 h-12 mx-auto text-solar-400" />
                    <p className="text-sm font-bold text-white">{selectedFile?.name}</p>
                    <p className="text-xs text-slate-300 max-w-md mx-auto">
                      Browser inline preview is unavailable for this image encoding (e.g., HEIC/TIFF),
                      but the backend decoder supports it directly for AI inspection.
                    </p>
                  </div>
                )}
                <button
                  type="button"
                  onClick={handleClear}
                  className="absolute top-3 right-3 p-2 bg-slate-900/80 hover:bg-slate-900 text-white rounded-xl backdrop-blur-sm transition-colors shadow-md"
                  title="Remove image"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-4 rounded-xl bg-slate-50 border border-slate-200/80">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    System Capacity (kWp) <span className="text-slate-400 font-normal">• Optional</span>
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.1"
                    value={systemCapacityInput}
                    onChange={(e) => setSystemCapacityInput(e.target.value)}
                    placeholder="e.g., 5.0"
                    data-testid="dust-capacity-input"
                    className="w-full px-3 py-2 text-xs rounded-lg border border-slate-300 bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-forest-600/30 focus:border-forest-700"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    Expected Monthly Generation (kWh) <span className="text-slate-400 font-normal">• Optional</span>
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={expectedGenInput}
                    onChange={(e) => setExpectedGenInput(e.target.value)}
                    placeholder="e.g., 600"
                    data-testid="dust-expected-gen-input"
                    className="w-full px-3 py-2 text-xs rounded-lg border border-slate-300 bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-forest-600/30 focus:border-forest-700"
                  />
                </div>
              </div>

              <div className="flex flex-col sm:flex-row justify-between items-center gap-4">
                <div className="text-xs text-slate-600 space-y-1 text-center sm:text-left">
                  <div>
                    File: <strong>{selectedFile?.name}</strong> • Size:{' '}
                    <strong>{((selectedFile?.size || 0) / 1024).toFixed(1)} KB</strong>
                  </div>
                  <div className="flex items-center justify-center sm:justify-start space-x-3">
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="text-forest-700 hover:text-forest-900 font-semibold underline"
                    >
                      Replace image
                    </button>
                    <span className="text-slate-400">•</span>
                    <span className="text-slate-500">Or drop a new image onto the card</span>
                  </div>
                </div>

                <button
                  type="button"
                  disabled={!canAnalyze}
                  onClick={handleAnalyze}
                  data-testid="analyze-dust-btn"
                  className="w-full sm:w-auto inline-flex items-center justify-center px-7 py-3 rounded-xl text-sm font-bold bg-forest-900 text-white hover:bg-forest-800 transition-colors shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {analyzing ? (
                    <>
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                      <span>Analyzing Image...</span>
                    </>
                  ) : engineState !== 'ready' ? (
                    <span>Waiting for AI Engine...</span>
                  ) : (
                    <>
                      <Sparkles className="w-4 h-4 mr-2 text-solar-400" />
                      <span>Analyze Panel Cleanliness</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          )}
        </div>

        {errorMsg && (
          <div
            data-testid="dust-error-banner"
            className="mb-6 p-4 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm flex items-start space-x-2"
          >
            <AlertTriangle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Prediction Result Card */}
        {result && (
          <div className="bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-sm space-y-6 mb-8">
            <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 border-b border-slate-100 pb-5">
              <div>
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Classification Result
                </span>
                <h3 className="text-2xl font-extrabold text-slate-900 mt-1 flex items-center space-x-3">
                  <span>Surface Status:</span>
                  <span
                    data-testid="dust-classification-value"
                    className={
                      result.classification === 'Non-Solar'
                        ? 'text-rose-600'
                        : result.classification === 'Indeterminate'
                        ? 'text-slate-700'
                        : result.classification === 'Dusty'
                        ? 'text-amber-600'
                        : 'text-emerald-700'
                    }
                  >
                    {result.classification === 'Indeterminate'
                      ? 'Inconclusive (Close-Up Needed)'
                      : result.dust_level === 'heavy'
                      ? 'Heavy Dust (High Soiling)'
                      : result.dust_level === 'medium'
                      ? 'Medium Dust (Moderate Soiling)'
                      : result.dust_level === 'low'
                      ? 'Low Dust (Clean)'
                      : result.classification}
                  </span>
                </h3>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {result.dust_level && (
                  <span
                    data-testid="dust-level-badge"
                    className={`inline-flex items-center px-3 py-1 rounded-full text-xs font-extrabold uppercase tracking-wider border ${
                      result.dust_level === 'heavy'
                        ? 'bg-rose-100 text-rose-800 border-rose-300'
                        : result.dust_level === 'medium'
                        ? 'bg-amber-100 text-amber-800 border-amber-300'
                        : 'bg-emerald-100 text-emerald-800 border-emerald-300'
                    }`}
                  >
                    Dust Level: {result.dust_level}
                  </span>
                )}
                {result.is_demo && <DemoBadge label="HEURISTIC PREVIEW" />}
                <ModelStatusBadge status={result.model_status} />
              </div>
            </div>

            {/* 1. Gatekeeper Verification Status */}
            <div
              data-testid="dust-gatekeeper-card"
              className={`p-3.5 rounded-xl border text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2 ${
                result.is_solar_panel === false || result.classification === 'Non-Solar'
                  ? 'bg-rose-50 border-rose-200 text-rose-900'
                  : result.classification === 'Indeterminate'
                  ? 'bg-amber-50 border-amber-200 text-amber-900'
                  : 'bg-emerald-50/70 border-emerald-200 text-emerald-900'
              }`}
            >
              <div className="flex items-center space-x-2 font-semibold">
                <ShieldCheck className="w-4 h-4 shrink-0" />
                <span>
                  Gatekeeper Verification:{' '}
                  {result.is_solar_panel === false || result.classification === 'Non-Solar'
                    ? 'Non-Solar / Filtered Out'
                    : result.classification === 'Indeterminate'
                    ? 'Solar Panels Detected — Framing/Quality Unsuitable'
                    : 'Verified Solar Panel Image'}
                </span>
              </div>
              {result.gatekeeper_confidence != null && (
                <span className="font-bold">
                  Gatekeeper Score: {(result.gatekeeper_confidence * 100).toFixed(1)}%
                </span>
              )}
            </div>

            {/* 2 & 3. Score, Estimated Power Loss & Resolution */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-100">
                <span className="text-xs text-slate-500 font-medium">
                  Raw Model Score (Uncalibrated)
                </span>
                <p className="text-2xl font-extrabold text-slate-900 mt-1">
                  {result.model_score != null ? `${(result.model_score * 100).toFixed(1)}%` : 'N/A'}
                </p>
                <span className="text-[11px] text-slate-500 block leading-snug mt-0.5">
                  {result.score_interpretation ||
                    (result.is_demo
                      ? 'Preliminary heuristic'
                      : 'Raw neural-network sigmoid score — not calibrated dust probability')}
                </span>
              </div>

              <div
                data-testid="dust-loss-card"
                className="p-4 rounded-xl bg-amber-50/60 border border-amber-200/80"
              >
                <span className="text-xs text-amber-900 font-semibold flex items-center space-x-1">
                  <Zap className="w-3.5 h-3.5 text-amber-600" />
                  <span>Estimated Power Loss</span>
                </span>
                <p className="text-2xl font-extrabold text-slate-900 mt-1">
                  {result.estimated_loss_pct_min != null && result.estimated_loss_pct_max != null
                    ? `~${result.estimated_loss_pct_min}%–${result.estimated_loss_pct_max}%${
                        result.dust_level === 'heavy' ? '+' : ''
                      }`
                    : 'Not Estimated'}
                </p>
                <span className="text-[11px] text-slate-600 block leading-snug mt-0.5">
                  {result.estimated_loss_summary || 'Upload a clear close-up solar photo to estimate loss.'}
                </span>
                {result.estimated_energy_loss ? (
                  <span
                    data-testid="dust-energy-loss-impact"
                    className="text-[11px] font-semibold text-amber-900 block mt-1.5 pt-1.5 border-t border-amber-200/70"
                  >
                    {result.estimated_energy_loss.summary}
                  </span>
                ) : (
                  result.dust_level && (
                    <span className="text-[11px] text-slate-500 block mt-1.5 pt-1.5 border-t border-amber-200/50">
                      Optional: Enter System Capacity (kWp) or Expected Generation (kWh) above to calculate estimated kWh impact.
                    </span>
                  )
                )}
              </div>

              <div className="p-4 rounded-xl bg-slate-50 border border-slate-100">
                <span className="text-xs text-slate-500 font-medium">Processed Resolution</span>
                <p className="text-2xl font-extrabold text-slate-900 mt-1">
                  {result.image_width} × {result.image_height}
                </p>
                <span className="text-[11px] text-slate-500 block">Resampled to 224×224 RGB</span>
                {result.urgency && (
                  <span className="inline-block mt-1.5 text-[11px] font-bold text-forest-800">
                    Urgency: {result.urgency}
                  </span>
                )}
              </div>
            </div>

            {result.quality_warnings && result.quality_warnings.length > 0 && result.classification !== 'Indeterminate' && (
              <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs space-y-1">
                <div className="font-bold flex items-center space-x-1.5">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                  <span>Image Quality Notice</span>
                </div>
                <ul className="list-disc pl-5 space-y-0.5">
                  {result.quality_warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            )}

            {result.classification === 'Indeterminate' && (
              <div
                data-testid="dust-uncertainty-notice"
                className="p-4 rounded-xl bg-amber-50 border border-amber-300 text-amber-950 text-xs leading-relaxed space-y-1.5"
              >
                <div className="font-bold flex items-center space-x-2">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                  <span>Out-of-Distribution / Low-Suitability Photo Notice</span>
                </div>
                <p>{result.explanation}</p>
                {result.uncertainty_reason && (
                  <p className="text-[11px] font-medium text-amber-900">
                    Trigger: {result.uncertainty_reason}
                  </p>
                )}
              </div>
            )}

            {/* 4. Cleaning Advisory & Step-by-Step Maintenance Instructions */}
            <div
              className={`p-5 rounded-xl border text-sm leading-relaxed space-y-3 ${
                result.classification === 'Non-Solar'
                  ? 'bg-rose-50 border-rose-200 text-rose-950'
                  : result.classification === 'Indeterminate'
                  ? 'bg-slate-50 border-slate-300 text-slate-900'
                  : result.classification === 'Dusty'
                  ? 'bg-amber-50 border-amber-200 text-amber-950'
                  : 'bg-emerald-50 border-emerald-200 text-emerald-950'
              }`}
            >
              <div className="flex items-center space-x-2 font-bold">
                <Droplets className="w-5 h-5 text-forest-700" />
                <span>
                  {result.classification === 'Non-Solar'
                    ? 'Image Verification Notice'
                    : result.classification === 'Indeterminate'
                    ? 'Insufficient Image Quality — No Cleaning Verdict'
                    : 'Maintenance Recommendation'}
                </span>
              </div>
              <p>{result.cleaning_recommendation}</p>
              {result.maintenance_steps && result.maintenance_steps.length > 0 && (
                <div className="border-t border-slate-200/50 pt-2.5">
                  <p className="text-xs font-bold flex items-center space-x-1.5 mb-1.5">
                    <Wrench className="w-3.5 h-3.5" />
                    <span>Step-by-Step Maintenance & Safety Protocol</span>
                  </p>
                  <ol className="list-decimal pl-5 space-y-1 text-xs">
                    {result.maintenance_steps.map((step, i) => (
                      <li key={i}>{step}</li>
                    ))}
                  </ol>
                </div>
              )}
              <p className="text-xs opacity-90 border-t border-slate-200/40 pt-2">
                <strong>
                  {result.classification === 'Non-Solar'
                    ? 'Upload Guidance:'
                    : result.classification === 'Indeterminate'
                    ? 'Close-Up Photo Guidance:'
                    : 'Safety Tip:'}
                </strong>{' '}
                {result.maintenance_tip}
              </p>
            </div>
          </div>
        )}

        {/* Academic Scope Notice */}
        <div className="p-6 rounded-2xl bg-slate-100 border border-slate-200 text-xs text-slate-600 space-y-2">
          <div className="flex items-center space-x-2 font-bold text-slate-900 text-sm">
            <Info className="w-4 h-4 text-forest-700" />
            <span>Academic Specification & Technical Scope</span>
          </div>
          <p className="leading-relaxed">
            RoofwiseBD&apos;s panel inspection subsystem runs a two-stage PyTorch pipeline: first verifying
            solar module authenticity via a <strong>MobileNetV2 Solar/Non-Solar Gatekeeper</strong>{' '}
            (<code>gatekeeper_mobilenet_v2.pt</code>), then classifying Clean vs Dusty surfaces using an{' '}
            <strong>EfficientNetB0 Clean/Dusty Classifier</strong> (<code>ml2_final_best_model.pt</code>).
          </p>
          <p>
            Images are decoded safely to RGB and resized to 224×224 normalized tensors. The pipeline
            performs whole-image condition classification and does not perform pixel-level semantic
            segmentation.
          </p>
        </div>
      </div>
    </div>
  );
};
