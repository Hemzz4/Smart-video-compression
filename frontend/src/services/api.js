import axios from 'axios';

const API_BASE = 'http://localhost:8000/api';

const apiClient = axios.create({
  baseURL: API_BASE,
});

export const uploadVideo = async (file, settings = {}, onUploadProgress) => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('settings', JSON.stringify(settings));
  const response = await apiClient.post('/videos/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    onUploadProgress,
  });
  return response.data;
};

export const importVideoFromUrl = async (url, settings = {}) => {
  const response = await apiClient.post('/videos/url', { url, settings });
  return response.data;
};

export const getVideoStatus = async (jobId) => {
  const response = await apiClient.get(`/videos/status/${jobId}`);
  return response.data;
};

export const getJobs = async () => {
  const response = await apiClient.get('/jobs');
  return response.data;
};

export const retryJob = async (jobId) => {
  const response = await apiClient.post(`/jobs/${jobId}/retry`);
  return response.data;
};

export const deleteJob = async (jobId) => {
  const response = await apiClient.delete(`/jobs/${jobId}`);
  return response.data;
};

export const getStats = async () => {
  const response = await apiClient.get('/jobs/stats');
  return response.data;
};

export const askVideoQuestion = async (jobId, message, apiKey = null, model = null) => {
  const response = await apiClient.post(`/chat/${jobId}`, {
    message,
    provider: 'nvidia',
    api_key: apiKey,
    model: model
  });
  return response.data;
};

// Video Q&A Studio (Powered by NVIDIA API)
export const uploadQAVideo = async (file, onUploadProgress) => {
  const formData = new FormData();
  formData.append('file', file);
  const response = await apiClient.post('/video-qa/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    onUploadProgress,
  });
  return response.data;
};

export const importQAVideoFromUrl = async (url) => {
  const response = await apiClient.post('/video-qa/url', { url });
  return response.data;
};

export const askVideoQA = async ({ sessionId, message, history = [], apiKey = null, model = null }) => {
  const response = await apiClient.post('/video-qa/chat', {
    session_id: sessionId,
    message,
    history,
    api_key: apiKey,
    model
  });
  return response.data;
};

export const getQAConfig = async () => {
  const response = await apiClient.get('/video-qa/config');
  return response.data;
};

export const saveQANvidiaKey = async (apiKey) => {
  const response = await apiClient.post('/video-qa/save-key', { api_key: apiKey });
  return response.data;
};

export const getQASessions = async () => {
  const response = await apiClient.get('/video-qa/sessions');
  return response.data;
};

export const getQASessionDetails = async (sessionId) => {
  const response = await apiClient.get(`/video-qa/session/${sessionId}`);
  return response.data;
};

// ==========================================
// JASPER (Joint Adaptive Semantic and Physical Encoding)
// ==========================================
export const processJasperVideo = async ({
  file,
  budgetVMb = 10.0,
  budgetTTokens = 800,
  lambdaTradeoff = 1.0,
  qualityFloorCrf = 34,
  onUploadProgress
}) => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('budget_v_mb', budgetVMb);
  formData.append('budget_t_tokens', budgetTTokens);
  formData.append('lambda_tradeoff', lambdaTradeoff);
  formData.append('quality_floor_crf', qualityFloorCrf);

  const response = await apiClient.post('/jasper/process', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress
  });
  return response.data;
};

export const getJasperJob = async (jobId) => {
  const response = await apiClient.get(`/jasper/job/${jobId}`);
  return response.data;
};

export const askJasperQA = async ({ jobId, question, apiKey = null, model = null }) => {
  const response = await apiClient.post('/jasper/qa', {
    job_id: jobId,
    question,
    api_key: apiKey,
    model
  });
  return response.data;
};

export const evaluateJasper = async ({ jobId = null, budgetVMb = 10.0, budgetTTokens = 800, lambdaTradeoff = 1.0 }) => {
  const response = await apiClient.post('/jasper/evaluate', {
    job_id: jobId,
    budget_v_mb: budgetVMb,
    budget_t_tokens: budgetTTokens,
    lambda_tradeoff: lambdaTradeoff
  });
  return response.data;
};

export const getJasperResearchAndPatents = async () => {
  const response = await apiClient.get('/jasper/research-patents');
  return response.data;
};

export const getVideoScorecard = async (jobId) => {
  const response = await apiClient.get(`/jasper/scorecard/${jobId}`);
  return response.data;
};

