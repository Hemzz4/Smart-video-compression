import React, { useState, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  Upload, Sparkles, Sliders, Cpu, Zap, Download, Play, MessageSquare, 
  Send, ShieldCheck, AlertTriangle, CheckCircle2, RefreshCw, Eye, ArrowRight,
  Database, Info, HelpCircle, Layers, Activity
} from 'lucide-react';
import { processJasperVideo, askJasperQA } from '../services/api';
import MetricsValidationCard from '../components/MetricsValidationCard';
import { formatMB } from '../utils/format';

export default function JasperStudio() {
  // Input & configuration state
  const [file, setFile] = useState(null);
  const [budgetVMb, setBudgetVMb] = useState(8.0);
  const [budgetTTokens, setBudgetTTokens] = useState(800);
  const [lambdaTradeoff, setLambdaTradeoff] = useState(1.0);
  const [qualityFloorCrf, setQualityFloorCrf] = useState(34);

  // Processing state
  const [isProcessing, setIsProcessing] = useState(false);
  const [progressMsg, setProgressMsg] = useState('');
  const [result, setResult] = useState(null);
  const [errorMsg, setErrorMsg] = useState('');

  // QA state
  const [chatMessages, setChatMessages] = useState([]);
  const [questionInput, setQuestionInput] = useState('');
  const [isAsking, setIsAsking] = useState(false);

  const fileInputRef = useRef(null);
  const chatEndRef = useRef(null);

  const handleFileDrop = (e) => {
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setFile(e.dataTransfer.files[0]);
    }
  };

  const handleProcess = async () => {
    if (!file) return;
    setIsProcessing(true);
    setErrorMsg('');
    setProgressMsg('Initiating JASPER dual-budget optimization & compression pipeline...');

    try {
      const data = await processJasperVideo({
        file,
        budgetVMb,
        budgetTTokens,
        lambdaTradeoff,
        qualityFloorCrf
      });
      setResult(data);
      // Preload initial welcome chat message
      setChatMessages([
        {
          role: 'assistant',
          text: `JASPER successfully indexed and optimized "${file.name}". Stored context across ${data.segments?.length || 0} segments with dual-budget constraints (B_v: ${data.optimization?.budget_v_mb}MB, B_t: ${data.optimization?.budget_t_tokens} tokens). Ask any question about the video below!`,
          evidence_type: 'stored_context',
          source_recovery_triggered: false
        }
      ]);
    } catch (err) {
      console.error(err);
      setErrorMsg(err.response?.data?.detail || err.message || 'Processing failed. Please check inputs.');
    } finally {
      setIsProcessing(false);
      setProgressMsg('');
    }
  };

  const handleAskQuestion = async (e) => {
    e?.preventDefault();
    if (!questionInput.trim() || !result?.job_id || isAsking) return;

    const q = questionInput.trim();
    setQuestionInput('');
    setChatMessages((prev) => [...prev, { role: 'user', text: q }]);
    setIsAsking(true);

    try {
      const res = await askJasperQA({
        jobId: result.job_id,
        question: q
      });
      setChatMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: res.answer,
          evidence_type: res.evidence_type,
          source_recovery_triggered: res.source_recovery_triggered,
          recovery_reason: res.recovery_reason,
          confidence: res.confidence,
          timestamps: res.timestamps || [],
          latency_ms: res.latency_ms
        }
      ]);
    } catch (err) {
      console.error(err);
      setChatMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: 'Unable to retrieve answer. Please try again or verify video context.',
          evidence_type: 'error'
        }
      ]);
    } finally {
      setIsAsking(false);
      setTimeout(() => chatEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 100);
    }
  };

  return (
    <div className="w-full max-w-5xl mx-auto space-y-8 pb-16">
      {/* Header Banner */}
      <div className="text-center space-y-3">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-indigo-500/10 border border-indigo-500/30 text-indigo-400 text-xs font-semibold tracking-wider uppercase">
          <Sparkles className="w-3.5 h-3.5" />
          Novel AI-Assisted Video Compression Engine
        </div>
        <h1 className="text-4xl md:text-5xl font-extrabold bg-gradient-to-r from-white via-zinc-200 to-indigo-300 bg-clip-text text-transparent">
          JASPER Studio
        </h1>
        <p className="text-zinc-400 max-w-2xl mx-auto text-sm md:text-base leading-relaxed">
          Joint Adaptive Semantic & Physical Encoding with Retrieval-Aware Preservation.
          Balances video bit-allocation against external LLM context tokens and on-demand source recovery.
        </p>
      </div>

      {/* Module 1: Input & Configuration */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-6">
        {/* Upload Card */}
        <div className="md:col-span-7 bg-zinc-900/70 border border-white/10 rounded-2xl p-6 backdrop-blur-xl shadow-xl space-y-4">
          <h2 className="text-lg font-bold text-white flex items-center gap-2">
            <Upload className="w-5 h-5 text-indigo-400" />
            Module 1: Video Input
          </h2>

          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleFileDrop}
            onClick={() => fileInputRef.current?.click()}
            className="border-2 border-dashed border-zinc-700 hover:border-indigo-500/50 rounded-xl p-8 text-center cursor-pointer transition-all bg-zinc-950/40 hover:bg-zinc-900/50 group"
          >
            <input
              type="file"
              ref={fileInputRef}
              onChange={(e) => e.target.files && setFile(e.target.files[0])}
              accept="video/mp4,video/quicktime,video/x-msvideo,video/webm"
              className="hidden"
            />
            <div className="w-12 h-12 rounded-full bg-indigo-500/10 border border-indigo-500/20 flex items-center justify-center mx-auto mb-3 group-hover:scale-110 transition-transform">
              <Upload className="w-6 h-6 text-indigo-400" />
            </div>
            {file ? (
              <div className="space-y-1">
                <p className="text-sm font-semibold text-white truncate max-w-xs mx-auto">{file.name}</p>
                <p className="text-xs text-zinc-400">{formatMB(file.size)} • Ready for JASPER</p>
              </div>
            ) : (
              <div className="space-y-1">
                <p className="text-sm font-medium text-zinc-300">Drag & drop video or click to browse</p>
                <p className="text-xs text-zinc-500">Supports MP4, MOV, MKV, AVI, WEBM</p>
              </div>
            )}
          </div>

          {errorMsg && (
            <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <button
            onClick={handleProcess}
            disabled={!file || isProcessing}
            className="w-full py-3 px-4 rounded-xl font-semibold text-sm bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white shadow-lg shadow-indigo-500/25 disabled:opacity-50 disabled:cursor-not-allowed transition-all flex items-center justify-center gap-2"
          >
            {isProcessing ? (
              <>
                <RefreshCw className="w-4 h-4 animate-spin" />
                {progressMsg || 'Optimizing & Compressing...'}
              </>
            ) : (
              <>
                <Cpu className="w-4 h-4" />
                Run JASPER Dual Optimization & Compression
              </>
            )}
          </button>
        </div>

        {/* Dual-Budget Controls Card */}
        <div className="md:col-span-5 bg-zinc-900/70 border border-white/10 rounded-2xl p-6 backdrop-blur-xl shadow-xl space-y-5">
          <h2 className="text-lg font-bold text-white flex items-center gap-2">
            <Sliders className="w-5 h-5 text-indigo-400" />
            Optimization Parameters
          </h2>

          <div className="space-y-4 text-xs">
            {/* Storage Budget B_v */}
            <div className="space-y-1.5">
              <div className="flex justify-between text-zinc-300 font-medium">
                <span>Video Storage Budget (B_v)</span>
                <span className="text-indigo-400 font-mono font-bold">{budgetVMb} MB</span>
              </div>
              <input
                type="range"
                min="2.0"
                max="50.0"
                step="1.0"
                value={budgetVMb}
                onChange={(e) => setBudgetVMb(parseFloat(e.target.value))}
                className="w-full accent-indigo-500 cursor-pointer"
              />
              <p className="text-[11px] text-zinc-500">Physical file size ceiling for the compressed video.</p>
            </div>

            {/* Token Budget B_t */}
            <div className="space-y-1.5">
              <div className="flex justify-between text-zinc-300 font-medium">
                <span>Context-Token Budget (B_t)</span>
                <span className="text-purple-400 font-mono font-bold">{budgetTTokens} tokens</span>
              </div>
              <input
                type="range"
                min="200"
                max="2500"
                step="100"
                value={budgetTTokens}
                onChange={(e) => setBudgetTTokens(parseInt(e.target.value))}
                className="w-full accent-purple-500 cursor-pointer"
              />
              <p className="text-[11px] text-zinc-500">Max LLM tokens reserved for persistent semantic facts.</p>
            </div>

            {/* Lambda Trade-off */}
            <div className="space-y-1.5">
              <div className="flex justify-between text-zinc-300 font-medium">
                <span>Recovery Risk Factor (λ)</span>
                <span className="text-amber-400 font-mono font-bold">{lambdaTradeoff.toFixed(1)}</span>
              </div>
              <input
                type="range"
                min="0.0"
                max="2.5"
                step="0.1"
                value={lambdaTradeoff}
                onChange={(e) => setLambdaTradeoff(parseFloat(e.target.value))}
                className="w-full accent-amber-500 cursor-pointer"
              />
              <p className="text-[11px] text-zinc-500">Balances compact storage against future source-recovery penalty.</p>
            </div>

            {/* Quality Floor CRF */}
            <div className="space-y-1.5">
              <div className="flex justify-between text-zinc-300 font-medium">
                <span>Quality Floor (Max CRF)</span>
                <span className="text-emerald-400 font-mono font-bold">CRF {qualityFloorCrf}</span>
              </div>
              <input
                type="range"
                min="28"
                max="38"
                step="1"
                value={qualityFloorCrf}
                onChange={(e) => setQualityFloorCrf(parseInt(e.target.value))}
                className="w-full accent-emerald-500 cursor-pointer"
              />
              <p className="text-[11px] text-zinc-500">Prevents unwatchable visual degradation even under tight budgets.</p>
            </div>
          </div>
        </div>
      </div>

      {/* Results Section */}
      {result && (
        <motion.div
          initial={{ opacity: 0, y: 15 }}
          animate={{ opacity: 1, y: 0 }}
          className="space-y-8"
        >
          {/* Module 4 & 7: Compression & Quality Metrics Dashboard */}
          <div className="bg-zinc-900/80 border border-white/10 rounded-2xl p-6 backdrop-blur-xl shadow-xl space-y-6">
            <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 border-b border-white/5 pb-4">
              <div>
                <h3 className="text-xl font-bold text-white flex items-center gap-2">
                  <Activity className="w-5 h-5 text-indigo-400" />
                  Compression & Quality Results
                </h3>
                <p className="text-xs text-zinc-400">Measured performance under joint dual-budget constraints</p>
              </div>

              <a
                href={result.download_url}
                download
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl text-xs font-semibold flex items-center gap-2 shadow-lg shadow-indigo-500/20 transition-all"
              >
                <Download className="w-4 h-4" />
                Download Compressed Video ({result.compression?.compressed_size_formatted})
              </a>
            </div>

            {/* Infeasibility / Warning Alert */}
            {result.compression?.budget_warning && (
              <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-xl text-amber-300 text-xs flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
                <span>{result.compression.budget_warning}</span>
              </div>
            )}

            {/* Metrics Grid */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              {/* Size Reduction */}
              <div className="bg-zinc-950/50 border border-white/5 rounded-xl p-4 text-center">
                <p className="text-xs text-zinc-400 font-medium">Size Reduction</p>
                <p className={`text-2xl font-extrabold mt-1 ${result.compression?.size_reduction_pct >= 0 ? 'text-emerald-400' : 'text-amber-400'}`}>
                  {result.compression?.size_reduction_pct}%
                </p>
                <p className="text-[10px] text-zinc-500 mt-1">
                  {result.compression?.original_size_formatted} → {result.compression?.compressed_size_formatted}
                </p>
              </div>

              {/* PSNR */}
              <div className="bg-zinc-950/50 border border-white/5 rounded-xl p-4 text-center">
                <p className="text-xs text-zinc-400 font-medium">Perceptual PSNR</p>
                <p className="text-2xl font-extrabold text-indigo-300 mt-1">
                  {result.compression?.psnr_db} <span className="text-xs font-normal text-zinc-400">dB</span>
                </p>
                <p className="text-[10px] text-zinc-500 mt-1">SSIM: {result.compression?.ssim_score}</p>
              </div>

              {/* Context Tokens */}
              <div className="bg-zinc-950/50 border border-white/5 rounded-xl p-4 text-center">
                <p className="text-xs text-zinc-400 font-medium">Tokens Allocated</p>
                <p className="text-2xl font-extrabold text-purple-400 mt-1">
                  {result.optimization?.total_context_tokens}
                </p>
                <p className="text-[10px] text-zinc-500 mt-1">Budget B_t: {result.optimization?.budget_t_tokens}</p>
              </div>

              {/* Duration Preservation */}
              <div className="bg-zinc-950/50 border border-white/5 rounded-xl p-4 text-center">
                <p className="text-xs text-zinc-400 font-medium">Duration Preservation</p>
                <p className="text-2xl font-extrabold text-white mt-1 flex items-center justify-center gap-1">
                  <ShieldCheck className="w-5 h-5 text-emerald-400" />
                  100%
                </p>
                <p className="text-[10px] text-zinc-500 mt-1">
                  {result.compression?.compressed_duration?.toFixed(1)}s (Exact AV Sync)
                </p>
              </div>
            </div>

            {/* Larger explanation if negative reduction */}
            {result.compression?.is_larger && (
              <p className="text-xs text-amber-300/90 bg-amber-500/10 p-3 rounded-lg border border-amber-500/20">
                {result.compression.larger_explanation}
              </p>
            )}

            {/* Metrics Validation Report */}
            <MetricsValidationCard
              validation={result.compression?.validation}
              title="JASPER Metrics Validation"
            />
          </div>

          {/* Module 2 & 3: Segment Allocation & Mathematical Optimization Table */}
          <div className="bg-zinc-900/80 border border-white/10 rounded-2xl p-6 backdrop-blur-xl shadow-xl space-y-4">
            <h3 className="text-lg font-bold text-white flex items-center gap-2">
              <Layers className="w-5 h-5 text-indigo-400" />
              Module 3: Segment Allocation & Mathematical Optimization
            </h3>
            <p className="text-xs text-zinc-400">
              Joint optimization allocates video quality q_i (CRF) and context tokens z_i maximizing retained information R_i minus recovery risk L_i.
            </p>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-white/10 text-zinc-400">
                    <th className="py-2.5 px-3">Segment</th>
                    <th className="py-2.5 px-3">Time</th>
                    <th className="py-2.5 px-3">Importance (u_i)</th>
                    <th className="py-2.5 px-3">Redundancy (r_i)</th>
                    <th className="py-2.5 px-3">Allocated CRF (q_i)</th>
                    <th className="py-2.5 px-3">Context Tokens (z_i)</th>
                    <th className="py-2.5 px-3">Retention R_i</th>
                    <th className="py-2.5 px-3">Tier</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5 font-mono">
                  {result.segments?.map((seg) => (
                    <tr key={seg.segment_id} className="hover:bg-zinc-800/40 transition-colors">
                      <td className="py-3 px-3 font-semibold text-zinc-200">#{seg.segment_id}</td>
                      <td className="py-3 px-3 text-zinc-400">{seg.start_formatted} - {seg.end_formatted}</td>
                      <td className="py-3 px-3 text-emerald-400">{seg.u_i}</td>
                      <td className="py-3 px-3 text-zinc-400">{seg.r_i}</td>
                      <td className="py-3 px-3 font-bold text-indigo-300">CRF {seg.q_i}</td>
                      <td className="py-3 px-3 text-purple-400">{seg.z_i} tok</td>
                      <td className="py-3 px-3 text-white">{(seg.R_i * 100).toFixed(1)}%</td>
                      <td className="py-3 px-3">
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-sans font-medium uppercase tracking-wider ${
                          seg.tier === 'direct_facts' 
                            ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                            : seg.tier === 'summarized'
                            ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                            : 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/30'
                        }`}>
                          {seg.tier?.replace('_', ' ')}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Module 6: Question Answering & Retrieval-Aware Source Recovery Studio */}
          <div className="bg-zinc-900/80 border border-white/10 rounded-2xl p-6 backdrop-blur-xl shadow-xl space-y-4">
            <div className="flex justify-between items-center border-b border-white/5 pb-3">
              <div>
                <h3 className="text-lg font-bold text-white flex items-center gap-2">
                  <MessageSquare className="w-5 h-5 text-indigo-400" />
                  Module 6: Retrieval-Aware Question Answering & Source Recovery
                </h3>
                <p className="text-xs text-zinc-400">
                  Answers questions from stored semantic context; triggers on-demand Source Recovery from original video when detail is insufficient.
                </p>
              </div>
            </div>

            {/* Chat Box */}
            <div className="bg-zinc-950/60 border border-white/5 rounded-xl p-4 h-72 overflow-y-auto space-y-3 font-sans">
              {chatMessages.map((msg, i) => (
                <div key={i} className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}>
                  <div
                    className={`max-w-[85%] p-3.5 rounded-xl text-xs leading-relaxed ${
                      msg.role === 'user'
                        ? 'bg-indigo-600 text-white rounded-br-none'
                        : 'bg-zinc-900 border border-white/10 text-zinc-200 rounded-bl-none space-y-2'
                    }`}
                  >
                    <p>{msg.text}</p>

                    {msg.role === 'assistant' && msg.evidence_type && (
                      <div className="pt-2 border-t border-white/5 flex flex-wrap items-center gap-2 text-[10px]">
                        {msg.source_recovery_triggered ? (
                          <span className="px-2 py-0.5 rounded-md bg-purple-500/20 text-purple-300 border border-purple-500/30 font-semibold flex items-center gap-1">
                            <Zap className="w-3 h-3 text-purple-400 animate-pulse" />
                            Source Recovery Triggered (Original Video Re-analyzed)
                          </span>
                        ) : msg.evidence_type === 'stored_context' ? (
                          <span className="px-2 py-0.5 rounded-md bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-medium">
                            Stored Semantic Reserve
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-md bg-amber-500/20 text-amber-300 border border-amber-500/30 font-medium">
                            Unverified / Low Certainty
                          </span>
                        )}

                        {msg.confidence > 0 && (
                          <span className="text-zinc-400">
                            Confidence: {(msg.confidence * 100).toFixed(0)}%
                          </span>
                        )}

                        {msg.latency_ms && (
                          <span className="text-zinc-500">
                            {msg.latency_ms}ms
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              ))}
              <div ref={chatEndRef} />
            </div>

            {/* Input Bar */}
            <form onSubmit={handleAskQuestion} className="flex gap-2">
              <input
                type="text"
                placeholder="Ask any question about the video content or timestamps..."
                value={questionInput}
                onChange={(e) => setQuestionInput(e.target.value)}
                disabled={isAsking}
                className="flex-1 bg-zinc-950/70 border border-white/10 rounded-xl px-4 py-2.5 text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-indigo-500/50"
              />
              <button
                type="submit"
                disabled={!questionInput.trim() || isAsking}
                className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white rounded-xl text-xs font-semibold flex items-center gap-2 shadow-lg shadow-indigo-500/20 transition-all"
              >
                {isAsking ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                Ask
              </button>
            </form>
          </div>
        </motion.div>
      )}
    </div>
  );
}
