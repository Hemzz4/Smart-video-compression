import React, { useEffect, useState } from 'react';
import { getStats } from '../services/api';
import { motion } from 'framer-motion';
import { Database, Film, HardDrive, Zap, RefreshCw, Activity } from 'lucide-react';
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip, BarChart, Bar, XAxis, YAxis, CartesianGrid } from 'recharts';

export default function Dashboard() {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);

  const fetchStats = async () => {
    setLoading(true);
    try {
      const data = await getStats();
      setStats(data);
    } catch (error) {
      console.error("Failed to fetch stats:", error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchStats();
    const interval = setInterval(fetchStats, 5000); // refresh every 5s
    return () => clearInterval(interval);
  }, []);

  const formatSize = (bytes) => {
    if (!bytes || bytes <= 0) return '0 B';
    const k = 1000;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  };

  const formatSizeInMB = (bytes) => {
    if (!bytes || bytes <= 0) return 0;
    return parseFloat((bytes / (1000 * 1000)).toFixed(2));
  };

  const calculateRatio = (original, compressed) => {
    if (!original || !compressed || original <= 0) return 0;
    return (100 - (compressed / original) * 100).toFixed(1);
  };

  const sceneData = stats ? [
    { name: 'Important Scenes', value: stats.total_important_scenes, color: '#10b981' },
    { name: 'Normal Scenes', value: stats.total_normal_scenes, color: '#52525b' }
  ] : [];

  const sizeData = stats ? [
    { name: 'Original', Size: formatSizeInMB(stats.total_original_size_bytes) },
    { name: 'Compressed', Size: formatSizeInMB(stats.total_compressed_size_bytes) }
  ] : [];

  return (
    <motion.div 
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -20 }}
      transition={{ duration: 0.3 }}
      className="w-full max-w-5xl mx-auto pb-12"
    >
      <div className="flex justify-between items-center mb-8">
        <div>
          <h2 className="text-4xl font-bold bg-gradient-to-r from-white to-zinc-400 bg-clip-text text-transparent tracking-tight">
            Analytics Dashboard
          </h2>
          <p className="text-zinc-400 mt-2 text-lg">System-wide AI compression metrics</p>
        </div>
        <button 
          onClick={fetchStats}
          className="p-3 bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 rounded-xl text-zinc-300 transition-all shadow-lg hover:shadow-indigo-500/10 flex items-center gap-2"
        >
          <RefreshCw className={`w-5 h-5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {!stats && !loading ? (
        <div className="text-center p-12 glass-panel text-zinc-400 text-lg">
          Failed to load stats.
        </div>
      ) : (
        <div className="space-y-6">
          
          {/* Hero Metric - Total Data Saved */}
          <motion.div 
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ delay: 0.1, type: "spring", bounce: 0.2 }}
            className="glass-panel p-8 relative overflow-hidden group border-indigo-500/30 shadow-[0_8px_30px_rgba(99,102,241,0.15)]"
          >
            <div className="absolute inset-0 bg-gradient-to-r from-indigo-500/10 via-purple-500/10 to-indigo-500/10 opacity-50 group-hover:opacity-100 transition-opacity duration-700 animate-gradient bg-[length:200%_auto]"></div>
            <div className="absolute top-0 right-0 w-64 h-64 bg-indigo-500/20 rounded-full blur-[100px] -mr-32 -mt-32 pointer-events-none mix-blend-screen animate-pulse"></div>

            <div className="relative z-10 flex flex-col md:flex-row items-center justify-between gap-6">
              <div className="flex items-center gap-5">
                <div className="bg-indigo-500/20 p-4 rounded-2xl border border-indigo-500/30 shadow-[0_0_20px_rgba(99,102,241,0.3)]">
                  <Database className="w-10 h-10 text-indigo-400" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-indigo-400 uppercase tracking-widest mb-1">Total Bandwidth Saved</h3>
                  <div className="flex items-end gap-3">
                    <p className="text-6xl font-extrabold text-white tracking-tighter drop-shadow-lg">
                      {stats ? formatSize(stats.total_bytes_saved) : '...'}
                    </p>
                    {stats && stats.total_original_size_bytes > 0 && (
                      <span className="text-emerald-400 font-bold mb-2 bg-emerald-500/10 px-2 py-1 rounded border border-emerald-500/20">
                        {calculateRatio(stats.total_original_size_bytes, stats.total_compressed_size_bytes)}% Smaller
                      </span>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </motion.div>

          {/* Grid of Secondary Metrics */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            
            <motion.div 
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.2 }}
              className="glass-panel p-6 relative overflow-hidden group hover:border-white/20 transition-all duration-300 hover:-translate-y-1 hover:shadow-xl"
            >
              <div className="absolute top-0 right-0 p-4 opacity-10 group-hover:opacity-30 transition-opacity">
                <Film className="w-24 h-24 text-white -mt-8 -mr-8" />
              </div>
              <div className="relative z-10">
                <div className="bg-zinc-800 p-2.5 rounded-lg inline-block mb-4 border border-zinc-700 shadow-inner">
                  <Film className="w-5 h-5 text-zinc-300" />
                </div>
                <h3 className="text-xs font-bold text-zinc-500 uppercase tracking-widest mb-1">Videos Compressed</h3>
                <p className="text-4xl font-bold text-white tracking-tight">
                  {stats ? stats.total_videos_compressed : '...'}
                </p>
              </div>
            </motion.div>

            <motion.div 
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.3 }}
              className="glass-panel p-6 relative overflow-hidden group hover:border-white/20 transition-all duration-300 hover:-translate-y-1 hover:shadow-xl"
            >
              <div className="absolute top-0 right-0 p-4 opacity-10 group-hover:opacity-30 transition-opacity">
                <HardDrive className="w-24 h-24 text-zinc-300 -mt-8 -mr-8" />
              </div>
              <div className="relative z-10">
                <div className="bg-zinc-800 p-2.5 rounded-lg inline-block mb-4 border border-zinc-700 shadow-inner">
                  <HardDrive className="w-5 h-5 text-zinc-400" />
                </div>
                <h3 className="text-xs font-bold text-zinc-500 uppercase tracking-widest mb-1">Total Original Size</h3>
                <p className="text-4xl font-bold text-zinc-300 tracking-tight">
                  {stats ? formatSize(stats.total_original_size_bytes) : '...'}
                </p>
              </div>
            </motion.div>

            <motion.div 
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.4 }}
              className="glass-panel p-6 relative overflow-hidden group hover:border-emerald-500/30 transition-all duration-300 hover:-translate-y-1 hover:shadow-xl hover:shadow-emerald-500/10"
            >
              <div className="absolute top-0 right-0 p-4 opacity-10 group-hover:opacity-30 transition-opacity">
                <Zap className="w-24 h-24 text-emerald-400 -mt-8 -mr-8" />
              </div>
              <div className="relative z-10">
                <div className="bg-emerald-500/10 p-2.5 rounded-lg inline-block mb-4 border border-emerald-500/20 shadow-inner">
                  <Zap className="w-5 h-5 text-emerald-400" />
                </div>
                <h3 className="text-xs font-bold text-emerald-500/80 uppercase tracking-widest mb-1">Final Compressed Size</h3>
                <p className="text-4xl font-bold text-emerald-400 tracking-tight">
                  {stats ? formatSize(stats.total_compressed_size_bytes) : '...'}
                </p>
              </div>
            </motion.div>
          </div>

          {/* Interactive Data Visualization */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-6">
            
            {/* Pie Chart: Scene Analysis */}
            <motion.div 
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.5 }}
              className="glass-panel p-6"
            >
              <h3 className="text-xl font-bold text-zinc-200 mb-6 flex items-center tracking-tight border-b border-zinc-800/50 pb-4">
                <div className="bg-purple-500/20 p-1.5 rounded-md mr-3 border border-purple-500/30">
                  <Activity className="w-5 h-5 text-purple-400" />
                </div>
                Scene Importance Breakdown
              </h3>
              
              <div className="h-[250px] w-full relative">
                {stats && (stats.total_important_scenes + stats.total_normal_scenes) > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={sceneData}
                        cx="50%"
                        cy="50%"
                        innerRadius={60}
                        outerRadius={90}
                        paddingAngle={5}
                        dataKey="value"
                        stroke="none"
                      >
                        {sceneData.map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={entry.color} />
                        ))}
                      </Pie>
                      <Tooltip 
                        contentStyle={{ backgroundColor: '#18181b', border: '1px solid #3f3f46', borderRadius: '8px' }}
                        itemStyle={{ color: '#e4e4e7' }}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="absolute inset-0 flex items-center justify-center text-zinc-500">
                    No scene data available yet.
                  </div>
                )}
              </div>
              <div className="flex justify-center gap-6 mt-2 text-sm text-zinc-400">
                <div className="flex items-center gap-2">
                  <div className="w-3 h-3 rounded-full bg-emerald-500"></div>
                  Important ({stats ? stats.total_important_scenes : 0})
                </div>
                <div className="flex items-center gap-2">
                  <div className="w-3 h-3 rounded-full bg-zinc-500"></div>
                  Normal ({stats ? stats.total_normal_scenes : 0})
                </div>
              </div>
            </motion.div>

            {/* Bar Chart: Data Sizes */}
            <motion.div 
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.6 }}
              className="glass-panel p-6"
            >
              <h3 className="text-xl font-bold text-zinc-200 mb-6 flex items-center tracking-tight border-b border-zinc-800/50 pb-4">
                <div className="bg-indigo-500/20 p-1.5 rounded-md mr-3 border border-indigo-500/30">
                  <Database className="w-5 h-5 text-indigo-400" />
                </div>
                Storage Comparison (MB)
              </h3>
              
              <div className="h-[250px] w-full relative">
                {stats && stats.total_original_size_bytes > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={sizeData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#3f3f46" vertical={false} />
                      <XAxis dataKey="name" stroke="#a1a1aa" tick={{fill: '#a1a1aa'}} axisLine={false} tickLine={false} />
                      <YAxis stroke="#a1a1aa" tick={{fill: '#a1a1aa'}} axisLine={false} tickLine={false} />
                      <Tooltip 
                        contentStyle={{ backgroundColor: '#18181b', border: '1px solid #3f3f46', borderRadius: '8px' }}
                        itemStyle={{ color: '#e4e4e7' }}
                        cursor={{fill: '#27272a'}}
                      />
                      <Bar dataKey="Size" radius={[4, 4, 0, 0]}>
                        {sizeData.map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={index === 0 ? '#52525b' : '#6366f1'} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="absolute inset-0 flex items-center justify-center text-zinc-500">
                    No size data available yet.
                  </div>
                )}
              </div>
              <div className="flex justify-center mt-6 text-sm text-zinc-400">
                Visualizing the overall reduction in storage footprint.
              </div>
            </motion.div>
          </div>
        </div>
      )}
    </motion.div>
  );
}
