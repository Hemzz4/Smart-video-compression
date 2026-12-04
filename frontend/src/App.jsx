import React from 'react';
import { BrowserRouter as Router, Routes, Route, useLocation } from 'react-router-dom';
import { AnimatePresence } from 'framer-motion';
import Home from './pages/Home';
import Upload from './pages/Upload';
import Processing from './pages/Processing';
import History from './pages/History';
import Dashboard from './pages/Dashboard';
import VideoQAStudio from './pages/VideoQAStudio';
import LectureTopics from './pages/LectureTopics';
import JasperEvaluation from './pages/JasperEvaluation';
import JasperStudio from './pages/JasperStudio';
import NavBar from './components/NavBar';

function AnimatedRoutes() {
  const location = useLocation();
  
  return (
    <AnimatePresence mode="wait">
      <Routes location={location} key={location.pathname}>
        <Route path="/" element={<Home />} />
        <Route path="/upload" element={<Upload />} />
        <Route path="/video-qa" element={<VideoQAStudio />} />
        <Route path="/processing/:jobId" element={<Processing />} />
        <Route path="/topics/:jobId" element={<LectureTopics />} />
        <Route path="/evaluation" element={<JasperEvaluation />} />
        <Route path="/jasper" element={<JasperStudio />} />
        <Route path="/history" element={<History />} />
        <Route path="/dashboard" element={<Dashboard />} />
      </Routes>
    </AnimatePresence>
  );
}

function AppContent() {
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const hideNav = params.get('screenshot') === '1' || params.get('hideNav') === '1';
  const isProcessingRoute = location.pathname.startsWith('/processing/');

  return (
    <div className={`w-full min-h-screen bg-transparent flex justify-center text-zinc-100 z-10 relative ${isProcessingRoute ? 'p-3 sm:p-4' : 'p-6'}`}>
      <div className={`${isProcessingRoute ? 'max-w-[1600px]' : 'max-w-6xl'} w-full`}>
        {!hideNav && <NavBar />}
        <main className={`w-full flex justify-center ${hideNav || isProcessingRoute ? 'pt-0' : 'pt-4'}`}>
          <AnimatedRoutes />
        </main>
      </div>
    </div>
  );
}

function App() {
  return (
    <Router>
      <AppContent />
    </Router>
  );
}

export default App;
