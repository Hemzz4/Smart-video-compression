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

function App() {
  return (
    <Router>
      <div className="w-full min-h-screen bg-transparent flex justify-center p-6 text-zinc-100 z-10 relative">
        <div className="max-w-5xl w-full">
          <NavBar />
          <main className="w-full flex justify-center pt-8">
            <AnimatedRoutes />
          </main>
        </div>
      </div>
    </Router>
  );
}

export default App;
