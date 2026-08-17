/**
 * Global type declarations for Consistency Tracker
 * Shared between main.ts and dashboard.ts
 */

// Note: Theme and FilterType are declared locally in each file to avoid conflicts

interface Habit {
  id: number;
  name: string;
  schedule_time: string;
  start_time: string | null;
  end_time: string | null;
  start_date: string | null;
  end_date: string | null;
  completed_today: boolean;
  total_completions: number;
  progress?: number;
  days_remaining?: number;
}

interface ParticlesConfig {
  particles: {
    number: { value: number; density: { enable: boolean; value_area: number } };
    color: { value: string[] };
    shape: { type: string; stroke: { width: number; color: string } };
    opacity: { value: number; random: boolean; anim: { enable: boolean; speed: number; opacity_min: number; sync: boolean } };
    size: { value: number; random: boolean; anim: { enable: boolean; speed: number; size_min: number; sync: boolean } };
    line_linked: { enable: boolean; distance: number; color: string; opacity: number; width: number };
    move: { enable: boolean; speed: number; direction: string; random: boolean; straight: boolean; out_mode: string; bounce: boolean };
  };
  interactivity: {
    detect_on: string;
    events: { onhover: { enable: boolean; mode: string }; onclick: { enable: boolean; mode: string }; resize: boolean };
    modes: { grab: { distance: number; line_linked: { opacity: number } }; push: { particles_nb: number } };
  };
  retina_detect: boolean;
}

interface SpeechRecognitionResultItem {
  readonly transcript: string;
}
interface SpeechRecognitionResultCustom {
  readonly 0: SpeechRecognitionResultItem;
}
interface SpeechRecognitionEventCustom extends Event {
  results: SpeechRecognitionResultCustom[];
}
interface SpeechRecognitionErrorEventCustom extends Event {
  error: string;
}
interface SpeechRecognitionInstanceCustom {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: (e: SpeechRecognitionEventCustom) => void;
  onerror: (e: SpeechRecognitionErrorEventCustom) => void;
  start(): void;
}
interface SpeechRecognitionConstructorCustom {
  new (): SpeechRecognitionInstanceCustom;
}

// Augment the Window interface
interface Window {
  applyTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  particlesJS?: (id: string, config: ParticlesConfig) => void;
  allHabitsData: Habit[];
  currentFilter: FilterType;
  searchQuery: string;
  startVoiceTracker: () => void;
  SpeechRecognitionCustom?: SpeechRecognitionConstructorCustom;
  webkitSpeechRecognition?: SpeechRecognitionConstructorCustom;
}
