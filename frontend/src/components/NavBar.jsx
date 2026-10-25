import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Video, History, Upload, Sparkles, Award, BarChart2 } from 'lucide-react';

export default function NavBar() {
  const location = useLocation();
  
  const navItems = [
    { path: '/upload', label: 'Upload', icon: Upload },
    { path: '/video-qa', label: 'Video QA', icon: Sparkles },
    { path: '/evaluation', label: 'Performance', icon: Award },
    { path: '/history', label: 'History', icon: History },
    { path: '/dashboard', label: 'Dashboard', icon: BarChart2 },
  ];

  return (
    <nav className="sticky top-6 z-50 bg-zinc-900/80 border border-white/15 rounded-full py-2.5 px-5 mb-10 backdrop-blur-2xl flex justify-between items-center shadow-[0_8px_32px_rgba(99,102,241,0.20)] mx-auto max-w-4xl w-full">
      <Link to="/" className="flex items-center gap-3 group shrink-0">
        <div className="bg-indigo-500/20 p-2 rounded-full group-hover:bg-indigo-500/30 transition-all duration-300 group-hover:shadow-[0_0_15px_rgba(99,102,241,0.5)]">
          <Video className="w-5 h-5 text-indigo-400 group-hover:scale-110 transition-transform duration-300" />
        </div>
        <span className="text-lg font-bold bg-gradient-to-r from-white to-zinc-400 bg-clip-text text-transparent tracking-tight hidden sm:inline">
          SmartCompress
        </span>
      </Link>
      
      <div className="flex gap-1 sm:gap-1.5 bg-zinc-950/60 p-1 rounded-full border border-white/5 overflow-x-auto">
        {navItems.map((item) => {
          const Icon = item.icon;
          const isActive = location.pathname === item.path;
          return (
            <Link 
              key={item.path}
              to={item.path} 
              className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all duration-200 whitespace-nowrap ${
                isActive 
                  ? 'bg-indigo-600 text-white shadow-md shadow-indigo-500/25' 
                  : 'text-zinc-400 hover:text-white hover:bg-zinc-800/60'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
