const AGENTS = [
  { id: 'general', name: 'General', icon: '🧠', desc: 'All-purpose AI assistant', descAr: 'مساعد شامل' },
  { id: 'coder', name: 'Coder', icon: '💻', desc: 'Programming & code review', descAr: 'برمجة' },
  { id: 'scientist', name: 'Scientist', icon: '🔬', desc: 'Science & research', descAr: 'علوم' },
  { id: 'translator', name: 'Translator', icon: '🌍', desc: 'Translation & languages', descAr: 'ترجمة' },
  { id: 'creative', name: 'Creative', icon: '🎨', desc: 'Writing & creativity', descAr: 'إبداع' },
  { id: 'tutor', name: 'Tutor', icon: '📚', desc: 'Teaching & education', descAr: 'تعليم' },
  { id: 'analyst', name: 'Analyst', icon: '📊', desc: 'Data & analysis', descAr: 'تحليل' },
  { id: 'philosopher', name: 'Philosopher', icon: '🤔', desc: 'Philosophy & ethics', descAr: 'فلسفة' },
  { id: 'health', name: 'Health', icon: '⚕️', desc: 'Health & wellness', descAr: 'صحة' }
];

function detectLanguage(text) {
  const patterns = {
    ar: /[\u0600-\u06FF]/,
    zh: /[\u4e00-\u9fff]/,
    ja: /[\u3040-\u309f\u30a0-\u30ff]/,
    ko: /[\uac00-\ud7af]/,
    ru: /[\u0400-\u04FF]/
  };
  for (const [lang, pattern] of Object.entries(patterns)) {
    if (pattern.test(text)) return lang;
  }
  return 'en';
}

async function generateResponse(input) {
  const agentId = (typeof state !== 'undefined' && state.agent) ? state.agent : 'general';
  const lang = (typeof state !== 'undefined' && state.lang) ? state.lang : detectLanguage(input);

  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message: input,
      agent: agentId,
      context: { lang }
    })
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`Chat API error (${res.status}): ${errText}`);
  }

  const data = await res.json();
  if (typeof state !== 'undefined' && data.model) {
    state.lastModel = data.model;
  }
  return data.response || 'No response';
}

function selfCorrect(response) {
  return response;
}
