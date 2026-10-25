import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import VideoUploader from '../components/VideoUploader';
import UrlInput from '../components/UrlInput';
import { uploadVideo, importVideoFromUrl } from '../services/api';
import { Settings2, ChevronDown } from 'lucide-react';

export default function Upload() {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const [showExpert, setShowExpert] = useState(false);
  
  const [settings, setSettings] = useState({
    codec: 'auto',
    resolution: 'original',
    bitrate: 'auto'
  });

  const handleFileUpload = async (file) => {
    try {
      setError('');
      setIsProcessing(true);
      const data = await uploadVideo(file, settings, () => {});
      localStorage.setItem('current_job_id', data.job_id);
      sessionStorage.setItem('current_job_id', data.job_id);
      navigate(`/processing/${data.job_id}`);
    } catch (err) {
      setError(err.response?.data?.detail || 'Something went wrong while preparing your video.');
      setIsProcessing(false);
    }
  };

  const handleUrlSubmit = async (url) => {
    try {
      setError('');
      setIsProcessing(true);
      const data = await importVideoFromUrl(url, settings);
      localStorage.setItem('current_job_id', data.job_id);
      sessionStorage.setItem('current_job_id', data.job_id);
      navigate(`/processing/${data.job_id}`);
    } catch (err) {
      setError(err.response?.data?.detail || 'We couldn\'t import this video URL.');
      setIsProcessing(false);
    }
  };

  return (
    <motion.div 
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -20 }}
      transition={{ duration: 0.3 }}
      className="py-12 w-full max-w-4xl mx-auto"
    >
      <h2 className="text-4xl font-bold tracking-tight mb-8">Upload</h2>

      {error && (
        <motion.div 
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: 'auto' }}
          className="bg-red-500/10 border border-red-500/50 text-red-400 p-4 rounded-xl mb-6 text-sm"
        >
          {error}
        </motion.div>
      )}

      {/* Expert Settings Panel */}
      <div className="mb-8">
        <button 
          onClick={() => setShowExpert(!showExpert)}
          className="flex items-center gap-2 text-sm font-semibold text-zinc-400 hover:text-indigo-400 transition-colors bg-zinc-900/50 px-4 py-2 rounded-lg border border-white/5 hover:border-indigo-500/30"
        >
          <Settings2 className="w-4 h-4" />
          Encoding Settings {showExpert ? 'Active' : ''}
          <motion.div
            animate={{ rotate: showExpert ? 180 : 0 }}
            transition={{ duration: 0.2 }}
          >
            <ChevronDown className="w-4 h-4 ml-1" />
          </motion.div>
        </button>

        <AnimatePresence>
          {showExpert && (
            <motion.div
              initial={{ opacity: 0, height: 0, y: -10 }}
              animate={{ opacity: 1, height: 'auto', y: 0 }}
              exit={{ opacity: 0, height: 0, y: -10 }}
              className="overflow-hidden mt-3"
            >
              <div className="glass-panel p-6 border-indigo-500/30 shadow-[0_10px_30px_rgba(99,102,241,0.1)]">
                <h3 className="text-indigo-400 font-bold mb-4 text-sm uppercase tracking-widest flex items-center gap-2">
                  <div className="w-2 h-2 rounded-full bg-indigo-500 animate-pulse"></div>
                  Advanced Compression Settings
                </h3>
                
                <div className="grid md:grid-cols-3 gap-6">
                  <div>
                    <label className="block text-xs font-semibold text-zinc-400 mb-2 uppercase tracking-wide">Output Codec</label>
                    <select 
                      value={settings.codec}
                      onChange={(e) => setSettings({...settings, codec: e.target.value})}
                      className="w-full bg-zinc-900 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-zinc-200 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 transition-colors"
                    >
                      <option value="auto">Auto (AI Choice)</option>
                      <option value="libx264">H.264 (Max Compatibility)</option>
                      <option value="libx265">H.265 / HEVC (Best Compression)</option>
                      <option value="libvpx-vp9">VP9 (Web Optimized)</option>
                    </select>
                  </div>
                  
                  <div>
                    <label className="block text-xs font-semibold text-zinc-400 mb-2 uppercase tracking-wide">Resolution Scaling</label>
                    <select 
                      value={settings.resolution}
                      onChange={(e) => setSettings({...settings, resolution: e.target.value})}
                      className="w-full bg-zinc-900 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-zinc-200 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 transition-colors"
                    >
                      <option value="original">Keep Original</option>
                      <option value="1080p">Force 1080p</option>
                      <option value="720p">Force 720p</option>
                      <option value="auto">Auto Downscale</option>
                    </select>
                  </div>
                  
                  <div>
                    <label className="block text-xs font-semibold text-zinc-400 mb-2 uppercase tracking-wide">Target Bitrate</label>
                    <select 
                      value={settings.bitrate}
                      onChange={(e) => setSettings({...settings, bitrate: e.target.value})}
                      className="w-full bg-zinc-900 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-zinc-200 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 transition-colors"
                    >
                      <option value="auto">Dynamic (AI Controlled)</option>
                      <option value="high">High Quality (Aggressive)</option>
                      <option value="medium">Balanced</option>
                      <option value="low">Max Compression (Lossy)</option>
                    </select>
                  </div>
                </div>
                
                <p className="text-xs text-zinc-500 mt-4 leading-relaxed bg-zinc-900/50 p-3 rounded-lg border border-white/5">
                  <strong className="text-zinc-300">Note:</strong> These settings configure base encoding presets. The AI will analyze keyframes and scenes to segment topics and maximize compression efficiency.
                </p>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <div className="grid md:grid-cols-2 gap-8">
        <div className="glass-panel p-8 relative overflow-hidden group hover:-translate-y-1 transition-transform duration-300">
          <div className="absolute inset-0 bg-gradient-to-br from-indigo-500/10 to-purple-500/10 opacity-0 group-hover:opacity-100 transition-opacity duration-300"></div>
          <h3 className="text-xl font-semibold mb-4 text-zinc-200 relative z-10">Local File</h3>
          <div className="relative z-10">
            <VideoUploader onUpload={handleFileUpload} disabled={isProcessing} />
          </div>
        </div>

        <div className="glass-panel p-8 relative overflow-hidden group hover:-translate-y-1 transition-transform duration-300">
          <div className="absolute inset-0 bg-gradient-to-bl from-purple-500/10 to-indigo-500/10 opacity-0 group-hover:opacity-100 transition-opacity duration-300"></div>
          <h3 className="text-xl font-semibold mb-4 text-zinc-200 relative z-10">YouTube / Video URL</h3>
          <div className="relative z-10">
            <UrlInput onSubmit={handleUrlSubmit} disabled={isProcessing} />
          </div>
        </div>
      </div>
    </motion.div>
  );
}
