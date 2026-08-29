/**
 * Consistency Tracker — Dashboard TypeScript Module
 * Handles: Habits CRUD, Stats, Heatmap, Chart, Modals,
 *          Chatbot, AI features, Voice tracker, Schedule.
 */

// ────────────────────────────────────────────────
//  Types & Interfaces
// ────────────────────────────────────────────────

/** Filter tab identifiers */
type FilterType = "all" | "morning" | "afternoon" | "evening" | "completed";

/** A single habit returned from the API */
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

/** API response when marking a habit complete */
interface MarkHabitResponse {
  completed: boolean;
}

/** Statistics returned from /api/stats */
interface HabitStats {
  current_streak: number;
  longest_streak: number;
  total_completed: number;
  consistency_score: number;
  ai_suggestion: string;
  weekly_progress: WeeklyProgressEntry[];
}

/** Single week-day progress entry */
interface WeeklyProgressEntry {
  date: string;
  count: number;
}

/** Heatmap data — date string to completion count map */
type HeatmapData = Record<string, number>;

/** AI habit generation API response */
interface AiHabitGenResponse {
  success: boolean;
  habits?: Array<{ name: string; schedule_time: string }>;
  error?: string;
}

/** AI coach API response */
interface AiCoachResponse {
  advice: string;
}

/** Chatbot API response */
interface ChatResponse {
  response?: string;
}

/** Badge progress configuration */
interface BadgeConfig {
  id: string;
  target: number;
}

/** Chart.js type stub (we use global Chart from CDN) */
declare const Chart: {
  defaults: { color: string };
  new (ctx: CanvasRenderingContext2D, config: ChartConfig): ChartInstance;
};
interface ChartInstance {
  data: { labels: string[]; datasets: Array<{ data: number[] }> };
  update(): void;
}
interface ChartGradient {
  addColorStop(offset: number, color: string): void;
}
interface ChartConfig {
  type: string;
  data: {
    labels: string[];
    datasets: Array<{
      label: string;
      data: number[];
      fill: boolean;
      backgroundColor: CanvasGradient | string;
      borderColor: string;
      borderWidth: number;
      tension: number;
      pointBackgroundColor: string;
      pointBorderColor: string;
      pointBorderWidth: number;
      pointRadius: number;
      pointHoverRadius: number;
    }>;
  };
  options: object;
}

// ────────────────────────────────────────────────
//  Global Dashboard State
// ────────────────────────────────────────────────

const _win = window as unknown as {
  allHabitsData: Habit[];
  currentFilter: FilterType;
  searchQuery: string;
  startVoiceTracker: () => void;
};

_win.allHabitsData = [];
_win.currentFilter = "all";
_win.searchQuery = "";

const getWin = () => _win;

let chartInstance: ChartInstance | null = null;

// ────────────────────────────────────────────────
//  Initialisation
// ────────────────────────────────────────────────

document.addEventListener("DOMContentLoaded", async (): Promise<void> => {
  // Fire data fetches in parallel
  const habitsPromise = loadHabits();
  const statsPromise = loadStats();
  loadHeatmap();
  initWidgets();

  // ── Add Habit Modal ──
  const modal = document.getElementById("add-modal") as HTMLElement | null;
  const openBtn = document.getElementById("open-add-modal") as HTMLButtonElement | null;
  const openBtn2 = document.getElementById("open-add-modal-2") as HTMLButtonElement | null;
  const closeBtn = document.getElementById("close-modal") as HTMLButtonElement | null;
  const saveBtn = document.getElementById("save-habit-btn") as HTMLButtonElement | null;

  if (openBtn && modal) openBtn.addEventListener("click", () => (modal.style.display = "flex"));
  if (openBtn2 && modal) openBtn2.addEventListener("click", () => (modal.style.display = "flex"));
  if (closeBtn && modal) closeBtn.addEventListener("click", () => (modal.style.display = "none"));

  if (saveBtn) {
    saveBtn.addEventListener("click", async (): Promise<void> => {
      const nameInput = document.getElementById("new-habit-name") as HTMLInputElement | null;
      const scheduleInput = document.getElementById("habit-schedule") as HTMLSelectElement | null;
      const startTimeInput = document.getElementById("habit-start-time") as HTMLInputElement | null;
      const endTimeInput = document.getElementById("habit-end-time") as HTMLInputElement | null;
      const startInput = document.getElementById("work-start") as HTMLInputElement | null;
      const endInput = document.getElementById("work-end") as HTMLInputElement | null;

      const name = nameInput?.value.trim() ?? "";
      const schedule_time = scheduleInput?.value ?? "Anytime";
      const start_time = startTimeInput?.value || null;
      const end_time = endTimeInput?.value || null;
      const start_date = startInput?.value || null;
      const end_date = endInput?.value || null;

      if (!name) return;
      saveBtn.disabled = true;

      try {
        const res = await fetch("/api/habits", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, schedule_time, start_time, end_time, start_date, end_date }),
        });
        if (res.ok) {
          if (nameInput) nameInput.value = "";
          if (scheduleInput) scheduleInput.value = "Anytime";
          if (startTimeInput) startTimeInput.value = "";
          if (endTimeInput) endTimeInput.value = "";
          if (startInput) startInput.value = "";
          if (endInput) endInput.value = "";
          if (modal) modal.style.display = "none";
          await loadHabits();
          await loadStats();
          showNotification(`✨ Habit "${name}" launched successfully!`);
        }
      } catch (e) {
        console.error(e);
      } finally {
        saveBtn.disabled = false;
      }
    });
  }

  // ── Export Report ──
  const exportBtn = document.getElementById("export-btn") as HTMLAnchorElement | null;
  if (exportBtn) {
    exportBtn.addEventListener("click", (e: Event) => {
      e.preventDefault();
      window.location.href = "/api/report";
    });
  }

  // ── Toast close ──
  const closeToastBtn = document.getElementById("close-toast") as HTMLButtonElement | null;
  if (closeToastBtn) {
    closeToastBtn.addEventListener("click", () => {
      const toast = document.getElementById("toast-notification");
      if (toast) toast.style.display = "none";
    });
  }

  // ── Filter Tabs ──
  const filterTabs = document.querySelectorAll<HTMLElement>(".filter-tab");
  filterTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      filterTabs.forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      _win.currentFilter = (tab.dataset.filter as FilterType) ?? "all";
      renderFilteredHabits();
    });
  });

  // ── Realtime Search ──
  const searchInput = document.getElementById("habit-search-input") as HTMLInputElement | null;
  if (searchInput) {
    searchInput.addEventListener("input", (e: Event) => {
      _win.searchQuery = (e.target as HTMLInputElement).value.toLowerCase().trim();
      renderFilteredHabits();
    });
  }

  // ── AI Habit Generator ──
  initAiHabitGenerator();

  // ── AI Coach ──
  initAiCoach();

  // ── Chatbot ──
  initChatbot();

  // ── Streak Notification ──
  const [habits, stats] = await Promise.all([habitsPromise, statsPromise]);
  if (habits && stats && habits.length > 0) {
    const anyCompletedToday = habits.some((h) => h.completed_today);
    if (!anyCompletedToday && stats.current_streak > 0) {
      showNotification(
        `Don't break your ${stats.current_streak}-day streak! Mark a habit done today. 🔥`
      );
    }
  }
});

// ────────────────────────────────────────────────
//  AI Habit Generator Modal
// ────────────────────────────────────────────────

function initAiHabitGenerator(): void {
  const aiGenModal = document.getElementById("ai-habit-gen-modal") as HTMLElement | null;
  const closeAiGenModalBtn = document.getElementById("close-ai-gen-modal") as HTMLButtonElement | null;
  const triggerAiGenBtn = document.getElementById("trigger-ai-gen-btn") as HTMLButtonElement | null;
  const aiGoalInput = document.getElementById("ai-goal-input") as HTMLInputElement | null;
  const aiGenPreviewBox = document.getElementById("ai-gen-preview-box") as HTMLElement | null;
  const aiGenHabitsList = document.getElementById("ai-gen-habits-list") as HTMLUListElement | null;

  document.querySelectorAll<HTMLElement>(".open-ai-gen-trigger").forEach((btn) => {
    btn.addEventListener("click", (e: Event) => {
      e.preventDefault();
      if (aiGenModal) {
        aiGenModal.style.display = "flex";
        if (aiGenPreviewBox) aiGenPreviewBox.style.display = "none";
      }
    });
  });

  if (closeAiGenModalBtn && aiGenModal) {
    closeAiGenModalBtn.addEventListener("click", () => {
      aiGenModal.style.display = "none";
      if (aiGenPreviewBox) aiGenPreviewBox.style.display = "none";
    });
  }

  document.querySelectorAll<HTMLElement>(".preset-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll<HTMLElement>(".preset-chip").forEach((c) =>
        c.classList.remove("active")
      );
      chip.classList.add("active");
      if (aiGoalInput) {
        aiGoalInput.value = chip.dataset.goal ?? "";
        aiGoalInput.focus();
      }
    });
  });

  if (triggerAiGenBtn) {
    triggerAiGenBtn.addEventListener("click", async (): Promise<void> => {
      const goal = aiGoalInput?.value.trim() ?? "";
      if (!goal) return;
      triggerAiGenBtn.disabled = true;
      triggerAiGenBtn.innerHTML =
        '<i class="fa-solid fa-wand-magic-sparkles fa-spin"></i> Generating AI Habit...';

      try {
        const res = await fetch("/api/ai/generate-habits", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ goal }),
        });
        const data: AiHabitGenResponse = await res.json();
        if (res.ok && data.success && data.habits) {
          if (aiGenPreviewBox && aiGenHabitsList) {
            aiGenHabitsList.innerHTML = data.habits
              .map(
                (h) => `
              <li>
                <span><i class="fa-solid fa-sparkles text-gradient"></i> ${h.name}</span>
                <span class="schedule-pill pill-${(h.schedule_time || "anytime").toLowerCase()}">${
                  h.schedule_time || "Anytime"
                }</span>
              </li>`
              )
              .join("");
            aiGenPreviewBox.style.display = "block";
          }
          const habitName = data.habits[0]?.name || goal;
          showNotification(`✨ Habit "${habitName}" added to Action Plan!`);
          await loadHabits();
          await loadStats();
          setTimeout(() => {
            if (aiGenModal) aiGenModal.style.display = "none";
            if (aiGoalInput) aiGoalInput.value = "";
          }, 2500);
        }
      } catch (e) {
        console.error(e);
      } finally {
        triggerAiGenBtn.disabled = false;
        triggerAiGenBtn.innerHTML = '<i class="fa-solid fa-bolt"></i> Generate Habit with AI';
      }
    });
  }

}

// ────────────────────────────────────────────────
//  AI Coach Modal
// ────────────────────────────────────────────────

function initAiCoach(): void {
  const aiCoachModal = document.getElementById("ai-coach-modal") as HTMLElement | null;
  const closeAiCoachModalBtn = document.getElementById("close-ai-coach-modal") as HTMLButtonElement | null;
  const triggerAiCoachBtn = document.getElementById("trigger-ai-coach-btn") as HTMLButtonElement | null;
  const aiCoachQuestionInput = document.getElementById("ai-coach-question-input") as HTMLInputElement | null;
  const aiCoachResultBox = document.getElementById("ai-coach-result-box") as HTMLElement | null;

  document.querySelectorAll<HTMLElement>(".open-ai-coach-trigger").forEach((btn) => {
    btn.addEventListener("click", (e: Event) => {
      e.preventDefault();
      if (aiCoachModal) aiCoachModal.style.display = "flex";
    });
  });

  if (closeAiCoachModalBtn && aiCoachModal) {
    closeAiCoachModalBtn.addEventListener("click", () => (aiCoachModal.style.display = "none"));
  }

  document.querySelectorAll<HTMLElement>(".preset-coach-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll<HTMLElement>(".preset-coach-chip").forEach((c) =>
        c.classList.remove("active")
      );
      chip.classList.add("active");
      if (aiCoachQuestionInput) {
        aiCoachQuestionInput.value = chip.dataset.question ?? "";
        aiCoachQuestionInput.focus();
      }
    });
  });

  if (triggerAiCoachBtn) {
    triggerAiCoachBtn.addEventListener("click", async (): Promise<void> => {
      const question = aiCoachQuestionInput?.value.trim() ?? "";
      triggerAiCoachBtn.disabled = true;
      triggerAiCoachBtn.innerHTML =
        '<i class="fa-solid fa-brain fa-spin"></i> Consulting AI Coach...';

      try {
        const res = await fetch("/api/ai/coach-advice", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question }),
        });
        const data: AiCoachResponse = await res.json();
        if (res.ok && data.advice && aiCoachResultBox) {
          aiCoachResultBox.style.display = "block";
          aiCoachResultBox.innerHTML = `<strong><i class="fa-solid fa-quote-left text-violet"></i> AI Coach Advice:</strong><br><br>${data.advice.replace(
            /\n/g,
            "<br>"
          )}`;
        }
      } catch (e) {
        console.error(e);
      } finally {
        triggerAiCoachBtn.disabled = false;
        triggerAiCoachBtn.innerHTML =
          '<i class="fa-solid fa-brain"></i> Get Instant Coaching Advice';
      }
    });
  }
}

// ────────────────────────────────────────────────
//  Chatbot
// ────────────────────────────────────────────────

function initChatbot(): void {
  const chatbotToggle = document.getElementById("chatbot-toggle") as HTMLElement | null;
  const chatbotWindow = document.getElementById("chatbot-window") as HTMLElement | null;
  const closeChatbot = document.getElementById("close-chatbot") as HTMLElement | null;
  const chatbotSend = document.getElementById("chatbot-send") as HTMLButtonElement | null;
  const chatbotInput = document.getElementById("chatbot-input") as HTMLInputElement | null;
  const chatbotMessages = document.getElementById("chatbot-messages") as HTMLElement | null;

  if (chatbotToggle && chatbotWindow) {
    chatbotToggle.addEventListener("click", () => {
      chatbotWindow.style.display =
        chatbotWindow.style.display === "none" || chatbotWindow.style.display === ""
          ? "flex"
          : "none";
    });
  }

  if (closeChatbot && chatbotWindow) {
    closeChatbot.addEventListener("click", () => (chatbotWindow.style.display = "none"));
  }

  async function sendChatMessage(): Promise<void> {
    if (!chatbotInput || !chatbotMessages) return;
    const text = chatbotInput.value.trim();
    if (!text) return;

    const userMsgDiv = document.createElement("div");
    userMsgDiv.className = "message user-message";
    userMsgDiv.textContent = text;
    chatbotMessages.appendChild(userMsgDiv);
    chatbotInput.value = "";
    chatbotMessages.scrollTop = chatbotMessages.scrollHeight;

    const aiMsgDiv = document.createElement("div");
    aiMsgDiv.className = "message ai-message";
    aiMsgDiv.innerHTML = '<i class="fa-solid fa-ellipsis fa-fade"></i>';
    chatbotMessages.appendChild(aiMsgDiv);
    chatbotMessages.scrollTop = chatbotMessages.scrollHeight;

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });
      const data: ChatResponse = await res.json();
      aiMsgDiv.textContent =
        res.ok && data.response
          ? data.response
          : "Stay focused and keep taking small steps today!";
    } catch {
      aiMsgDiv.textContent = "Consistency is built step by step. Keep going!";
    }
    chatbotMessages.scrollTop = chatbotMessages.scrollHeight;
  }

  if (chatbotSend) chatbotSend.addEventListener("click", sendChatMessage);
  if (chatbotInput) {
    chatbotInput.addEventListener("keypress", (e: KeyboardEvent) => {
      if (e.key === "Enter") sendChatMessage();
    });
  }
}

// ────────────────────────────────────────────────
//  Load Habits
// ────────────────────────────────────────────────

async function loadHabits(): Promise<Habit[] | null> {
  const container = document.getElementById("habits-container");
  if (!container) return null;

  try {
    const res = await fetch("/api/habits");
    if (!res.ok) throw new Error("Failed to fetch habits");
    const habits: Habit[] = await res.json();

    _win.allHabitsData = habits ?? [];
    updateTabCounts(_win.allHabitsData);
    renderFilteredHabits();

    if (typeof updateSchedule === "function") {
      updateSchedule(_win.allHabitsData);
    }
    return _win.allHabitsData;
  } catch (e) {
    container.innerHTML = `
      <div class="empty-state-card">
        <i class="fa-solid fa-circle-exclamation empty-state-icon"></i>
        <p style="color: var(--text-muted);">Unable to load habits right now. Click + to add a new habit!</p>
      </div>
    `;
    console.error(e);
    return null;
  }
}

// ────────────────────────────────────────────────
//  Tab Count Badges
// ────────────────────────────────────────────────

function updateTabCounts(habits: Habit[]): void {
  let countAll = habits.length;
  let countMorning = 0;
  let countAfternoon = 0;
  let countEvening = 0;
  let countCompleted = 0;

  habits.forEach((h) => {
    const sched = (h.schedule_time ?? "").toLowerCase();
    if (sched === "morning") countMorning++;
    else if (sched === "afternoon") countAfternoon++;
    else if (sched === "evening") countEvening++;
    if (h.completed_today) countCompleted++;
  });

  const setBadge = (id: string, count: number): void => {
    const el = document.getElementById(id);
    if (el) el.textContent = String(count);
  };

  setBadge("badge-count-all", countAll);
  setBadge("badge-count-morning", countMorning);
  setBadge("badge-count-afternoon", countAfternoon);
  setBadge("badge-count-evening", countEvening);
  setBadge("badge-count-completed", countCompleted);
}

// ────────────────────────────────────────────────
//  Render Filtered Habits
// ────────────────────────────────────────────────

function renderFilteredHabits(): void {
  const container = document.getElementById("habits-container");
  if (!container) return;

  const habits = _win.allHabitsData;
  const filter = _win.currentFilter;
  const query = _win.searchQuery;

  const filtered = habits.filter((h) => {
    const sched = (h.schedule_time ?? "anytime").toLowerCase();
    let matchesTab = true;
    if (filter === "completed") {
      matchesTab = !!h.completed_today;
    } else if (filter !== "all") {
      matchesTab = sched === filter.toLowerCase();
    }
    const matchesSearch = query
      ? h.name.toLowerCase().includes(query) || sched.includes(query)
      : true;
    return matchesTab && matchesSearch;
  });

  container.innerHTML = "";

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="empty-state-card">
        <i class="fa-solid fa-folder-open empty-state-icon"></i>
        <p>No habits found matching your filter. Click <strong>+ Add Habit</strong> to create one!</p>
      </div>
    `;
    return;
  }

  filtered.forEach((habit) => {
    const div = document.createElement("div");
    const isDone = habit.completed_today;
    div.className = `habit-card-item ${isDone ? "completed" : ""}`;

    const schedLower = (habit.schedule_time ?? "").toLowerCase();
    let schedulePillIcon = "fa-clock";
    let pillClass = "pill-anytime";
    if (schedLower === "morning") { schedulePillIcon = "fa-sun"; pillClass = "pill-morning"; }
    else if (schedLower === "afternoon") { schedulePillIcon = "fa-cloud-sun"; pillClass = "pill-afternoon"; }
    else if (schedLower === "evening") { schedulePillIcon = "fa-moon"; pillClass = "pill-evening"; }

    const scheduleBadge = habit.schedule_time
      ? `<span class="schedule-pill ${pillClass}"><i class="fa-solid ${schedulePillIcon}"></i> ${habit.schedule_time}</span>`
      : "";

    let timeBadge = "";
    if (habit.start_time) {
      const formattedStart = formatTime12h(habit.start_time);
      if (habit.end_time) {
        const formattedEnd = formatTime12h(habit.end_time);
        const dur = calculateTimeDuration(habit.start_time, habit.end_time);
        timeBadge = `<span class="time-range-badge" style="font-size:0.75rem; color:var(--text-muted);"><i class="fa-regular fa-clock text-cyan"></i> ${formattedStart} - ${formattedEnd}${dur ? ` (${dur})` : ""}</span>`;
      } else {
        timeBadge = `<span class="time-range-badge" style="font-size:0.75rem; color:var(--text-muted);"><i class="fa-regular fa-clock text-cyan"></i> ${formattedStart}</span>`;
      }
    }

    let progressHtml = "";
    if (habit.progress !== undefined && habit.progress !== null) {
      progressHtml = `
        <div style="margin-top: 6px; width: 100%; max-width: 320px;">
          <div style="display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--text-muted); margin-bottom: 3px;">
            <span>Progress: ${habit.progress}%</span>
            <span style="color: var(--orange);">${habit.days_remaining} days left</span>
          </div>
          <div class="habit-progress-bar-sm" style="width: 100%;">
            <div class="habit-progress-fill-sm" style="width: ${habit.progress}%;"></div>
          </div>
        </div>`;
    }

    const completionsCount = habit.total_completions ?? 0;
    const streakBadge =
      completionsCount > 0
        ? `<span style="font-size:0.75rem; color:var(--primary); font-weight:600;"><i class="fa-solid fa-fire text-orange"></i> ${completionsCount} done</span>`
        : "";

    const isWorkout = habit.name.toLowerCase().includes("workout");
    const detailUrl = isWorkout ? `/workout/${habit.id}` : `/tracker/${habit.id}`;

    div.innerHTML = `
      <div class="habit-main-col">
        <button class="habit-check-btn ${isDone ? "checked" : ""}" data-id="${habit.id}" title="${isDone ? "Mark Incomplete" : "Mark Complete"}">
          <i class="fa-solid fa-check"></i>
        </button>
        <div class="habit-details-col" style="cursor: pointer;">
          <div class="habit-title-row">
            <h3 class="habit-name">${habit.name}</h3>
            ${scheduleBadge}
            ${streakBadge}
          </div>
          <div class="habit-meta-row">${timeBadge}</div>
          ${progressHtml}
        </div>
      </div>
      <div class="habit-action-btns">
        <a href="${detailUrl}" class="btn-icon-subtle" title="Open Focus Room">
          <i class="fa-solid fa-arrow-right"></i>
        </a>
        <button class="btn-icon-subtle delete delete-habit-btn" data-id="${habit.id}" data-name="${habit.name}" title="Delete Habit">
          <i class="fa-solid fa-trash-can"></i>
        </button>
      </div>`;

    // Navigate to detail on card click
    div.querySelector<HTMLElement>(".habit-details-col")?.addEventListener("click", () => {
      window.location.href = detailUrl;
    });

    // Mark complete/incomplete
    div.querySelector<HTMLButtonElement>(".habit-check-btn")?.addEventListener(
      "click",
      async (e: MouseEvent): Promise<void> => {
        e.stopPropagation();
        const btn = e.currentTarget as HTMLButtonElement;
        btn.disabled = true;
        const id = btn.dataset.id;
        try {
          const markRes = await fetch(`/api/habits/${id}/mark`, { method: "POST" });
          if (markRes.ok) {
            const data: MarkHabitResponse = await markRes.json();
            if (data.completed) {
              btn.classList.add("checked");
              div.classList.add("completed");
              showNotification(`🔥 Great job! Completed "${habit.name}"`);
            } else {
              btn.classList.remove("checked");
              div.classList.remove("completed");
            }
            await loadHabits();
            await loadStats();
          }
        } catch (err) {
          console.error(err);
        } finally {
          btn.disabled = false;
        }
      }
    );

    // Delete habit
    div.querySelector<HTMLButtonElement>(".delete-habit-btn")?.addEventListener(
      "click",
      async (e: MouseEvent): Promise<void> => {
        e.stopPropagation();
        const btn = e.currentTarget as HTMLButtonElement;
        const id = btn.dataset.id;
        const name = btn.dataset.name ?? "habit";
        if (!confirm(`Are you sure you want to delete "${name}"?`)) return;
        btn.disabled = true;
        div.style.transition = "all 0.3s ease";
        div.style.opacity = "0";
        try {
          const delRes = await fetch(`/api/habits/${id}`, { method: "DELETE" });
          if (delRes.ok) {
            showNotification(`🗑️ Habit "${name}" deleted.`);
            await loadHabits();
            await loadStats();
          }
        } catch (err) {
          console.error(err);
          div.style.opacity = "1";
        } finally {
          btn.disabled = false;
        }
      }
    );

    container.appendChild(div);
  });
}

// ────────────────────────────────────────────────
//  Load Stats & Chart
// ────────────────────────────────────────────────

async function loadStats(): Promise<HabitStats | null> {
  try {
    const res = await fetch("/api/stats");
    if (!res.ok) return null;
    const stats: HabitStats = await res.json();
    if ((stats as unknown as { error?: string }).error) return null;

    animateValue("current-streak", 0, stats.current_streak ?? 0, 800, "");
    animateValue("longest-streak", 0, stats.longest_streak ?? 0, 800, "");
    animateValue("total-completed", 0, stats.total_completed ?? 0, 800, "");
    if (stats.consistency_score !== undefined) {
      animateValue("consistency-score", 0, stats.consistency_score, 800, "%");
    }

    const aiBox = document.getElementById("ai-suggestion-text");
    if (aiBox) aiBox.textContent = stats.ai_suggestion ?? "Keep up your consistency today!";

    updateBadges(stats.current_streak ?? 0, stats.longest_streak ?? 0);
    updateChart(stats.weekly_progress);
    return stats;
  } catch (e) {
    console.error("Stats Error:", e);
    return null;
  }
}

// ────────────────────────────────────────────────
//  Badge Progress
// ────────────────────────────────────────────────

function updateBadges(currentStreak: number, longestStreak: number): void {
  const maxStreak = Math.max(currentStreak, longestStreak);
  const badges: BadgeConfig[] = [
    { id: "badge-7", target: 7 },
    { id: "badge-30", target: 30 },
    { id: "badge-100", target: 100 },
  ];

  badges.forEach(({ id, target }) => {
    const el = document.getElementById(id);
    if (!el) return;
    const fill = el.querySelector<HTMLElement>(".badge-progress-fill");
    const count = el.querySelector<HTMLElement>(".badge-count");
    const pct = Math.min(100, Math.round((maxStreak / target) * 100));
    if (fill) fill.style.width = `${pct}%`;
    if (count) count.textContent = `${Math.min(maxStreak, target)}/${target}`;
    el.classList.toggle("locked", maxStreak < target);
  });
}

// ────────────────────────────────────────────────
//  Chart — Purple/Violet Palette
// ────────────────────────────────────────────────

function updateChart(progressData: WeeklyProgressEntry[] | undefined): void {
  if (!progressData) return;
  const canvas = (document.getElementById("weekly-chart") ??
    document.getElementById("progressChart")) as HTMLCanvasElement | null;
  if (!canvas) return;
  const ctx = canvas.getContext("2d")!;
  const labels = progressData.map((d) => d.date);
  const data = progressData.map((d) => d.count);

  if (chartInstance) {
    chartInstance.data.labels = labels;
    chartInstance.data.datasets[0].data = data;
    chartInstance.update();
    return;
  }

  const gradient = ctx.createLinearGradient(0, 0, 0, 200);
  gradient.addColorStop(0, "rgba(245, 158, 11, 0.45)");
  gradient.addColorStop(1, "rgba(245, 158, 11, 0.0)");

  Chart.defaults.color = "#a89f91";

  chartInstance = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "Habits Completed",
          data,
          fill: true,
          backgroundColor: gradient,
          borderColor: "#f59e0b",
          borderWidth: 3,
          tension: 0.4,
          pointBackgroundColor: "#fbbf24",
          pointBorderColor: "#0c0b08",
          pointBorderWidth: 2,
          pointRadius: 5,
          pointHoverRadius: 8,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: {
          beginAtZero: true,
          ticks: { stepSize: 1, color: "#a89f91" },
          grid: { color: "rgba(255, 255, 255, 0.04)" },
        },
        x: {
          ticks: { color: "#a89f91" },
          grid: { display: false },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "rgba(12, 11, 8, 0.95)",
          titleColor: "#fef8ee",
          bodyColor: "#fbbf24",
          borderColor: "rgba(245, 158, 11, 0.40)",
          borderWidth: 1,
          padding: 12,
          displayColors: false,
        },
      },
    },
  });
}

// ────────────────────────────────────────────────
//  Animate Value (number counter)
// ────────────────────────────────────────────────

function animateValue(
  id: string,
  start: number,
  end: number,
  duration: number,
  suffix: string
): void {
  const obj = document.getElementById(id);
  if (!obj) return;
  if (start === end) { obj.textContent = end + suffix; return; }

  let startTimestamp: number | null = null;

  const step = (timestamp: number): void => {
    if (!startTimestamp) startTimestamp = timestamp;
    const progress = Math.min((timestamp - startTimestamp) / duration, 1);
    obj.textContent = Math.floor(progress * (end - start) + start) + suffix;
    if (progress < 1) requestAnimationFrame(step);
  };

  requestAnimationFrame(step);
}

// ────────────────────────────────────────────────
//  Heatmap
// ────────────────────────────────────────────────

async function loadHeatmap(): Promise<void> {
  const container = (document.getElementById("heatmap-grid") ??
    document.getElementById("heatmap-container")) as HTMLElement | null;
  if (!container) return;

  try {
    const res = await fetch("/api/heatmap");
    if (!res.ok) throw new Error("Heatmap failed");
    const data: HeatmapData = await res.json();

    const today = new Date();
    let cellsHtml = "";

    for (let i = 29; i >= 0; i--) {
      const d = new Date(today);
      d.setDate(today.getDate() - i);
      const dateStr = d.toISOString().split("T")[0];
      const count = data[dateStr] ?? 0;
      const level = count === 0 ? 0 : count === 1 ? 1 : count === 2 ? 2 : count === 3 ? 3 : 4;
      const dayLabel = d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
      cellsHtml += `<div class="heatmap-cell level-${level}" title="${count} habits completed on ${dayLabel}"></div>`;
    }

    container.innerHTML = `
      <div class="heatmap-grid-cells">${cellsHtml}</div>
      <div class="heatmap-legend">
        <span>Less</span>
        <div class="legend-box heatmap-cell level-0"></div>
        <div class="legend-box heatmap-cell level-1"></div>
        <div class="legend-box heatmap-cell level-2"></div>
        <div class="legend-box heatmap-cell level-3"></div>
        <div class="legend-box heatmap-cell level-4"></div>
        <span>More</span>
      </div>`;
  } catch (e) {
    console.error("Heatmap Error:", e);
    if (container)
      container.innerHTML =
        '<p class="text-muted" style="font-size:0.8rem; text-align:center;">Heatmap activity tracking ready.</p>';
  }
}

// ────────────────────────────────────────────────
//  Widget Init
// ────────────────────────────────────────────────

function initWidgets(): void {
  const dateDisplay = document.getElementById("current-date");
  if (dateDisplay) {
    dateDisplay.textContent = new Date().toLocaleDateString("en-US", {
      weekday: "long",
      year: "numeric",
      month: "long",
      day: "numeric",
    });
  }
}

// ────────────────────────────────────────────────
//  Time Utilities
// ────────────────────────────────────────────────

function formatTime12h(timeStr: string): string {
  if (!timeStr) return "";
  if (timeStr.includes("AM") || timeStr.includes("PM")) return timeStr;
  const parts = timeStr.split(":");
  if (parts.length < 2) return timeStr;
  let hours = parseInt(parts[0], 10);
  const minutes = parts[1];
  const ampm = hours >= 12 ? "PM" : "AM";
  hours = hours % 12 || 12;
  return `${hours < 10 ? "0" + hours : hours}:${minutes} ${ampm}`;
}

function calculateTimeDuration(startTimeStr: string, endTimeStr: string): string {
  if (!startTimeStr || !endTimeStr) return "";
  try {
    const parseToMinutes = (t: string): number => {
      if (t.includes("AM") || t.includes("PM")) {
        const parts = t.trim().split(" ");
        const [h, m] = parts[0].split(":").map(Number);
        let hrs = h;
        if (parts[1] === "PM" && hrs < 12) hrs += 12;
        if (parts[1] === "AM" && hrs === 12) hrs = 0;
        return hrs * 60 + m;
      }
      const [h, m] = t.split(":").map(Number);
      return h * 60 + m;
    };
    let diffMin = parseToMinutes(endTimeStr) - parseToMinutes(startTimeStr);
    if (diffMin <= 0 || diffMin > 180) diffMin = 45;
    const hrs = Math.floor(diffMin / 60);
    const mins = diffMin % 60;
    if (hrs > 0 && mins > 0) return `${hrs} hr ${mins} mins`;
    if (hrs > 0) return `${hrs} hr`;
    return `${mins} mins`;
  } catch {
    return "";
  }
}

// ────────────────────────────────────────────────
//  Schedule Widget
// ────────────────────────────────────────────────

interface ScheduleItem extends Habit {
  startTimeFormatted: string;
  endTimeFormatted: string;
  duration: string;
  sortKey: number;
}

function updateSchedule(habits: Habit[]): void {
  const list = document.getElementById("schedule-list");
  if (!list) return;

  if (!habits || habits.length === 0) {
    list.innerHTML =
      '<li style="text-align: center; color: var(--text-muted); padding: 1.5rem 0;"><i class="fa-solid fa-calendar-xmark text-muted"></i> No habits scheduled for today.</li>';
    return;
  }

  const scheduleItems: ScheduleItem[] = habits.map((h) => {
    let startTimeFormatted = "";
    let endTimeFormatted = "";
    let duration = "";
    let sortKey = 9999;

    if (h.start_time) {
      startTimeFormatted = formatTime12h(h.start_time);
      if (h.end_time) {
        endTimeFormatted = formatTime12h(h.end_time);
        duration = calculateTimeDuration(h.start_time, h.end_time);
      }
      const parts = h.start_time.split(":");
      if (parts.length >= 2) sortKey = parseInt(parts[0], 10) * 60 + parseInt(parts[1], 10);
    } else {
      const slot = (h.schedule_time ?? "Anytime").toLowerCase();
      if (slot === "morning") { startTimeFormatted = "08:00 AM"; endTimeFormatted = "09:00 AM"; duration = "1 hr"; sortKey = 480; }
      else if (slot === "afternoon") { startTimeFormatted = "02:00 PM"; endTimeFormatted = "03:00 PM"; duration = "1 hr"; sortKey = 840; }
      else if (slot === "evening") { startTimeFormatted = "06:30 PM"; endTimeFormatted = "07:30 PM"; duration = "1 hr"; sortKey = 1110; }
      else { startTimeFormatted = "Flexible"; sortKey = 9990; }
    }

    return { ...h, startTimeFormatted, endTimeFormatted, duration, sortKey };
  });

  scheduleItems.sort((a, b) => a.sortKey - b.sortKey);

  list.innerHTML = scheduleItems
    .map((item) => {
      const timeLabel = item.endTimeFormatted
        ? `${item.startTimeFormatted} - ${item.endTimeFormatted}`
        : item.startTimeFormatted;
      const durationTag = item.duration
        ? `<span class="schedule-duration-pill">${item.duration}</span>`
        : "";
      const schedLower = (item.schedule_time ?? "anytime").toLowerCase();
      let pillClass = "pill-anytime";
      if (schedLower === "morning") pillClass = "pill-morning";
      else if (schedLower === "afternoon") pillClass = "pill-afternoon";
      else if (schedLower === "evening") pillClass = "pill-evening";
      const isDone = item.completed_today;

      return `
        <li class="schedule-item-card ${isDone ? "completed-schedule-card" : ""}">
          <div class="schedule-item-left">
            <div class="schedule-time-badge">
              <i class="fa-regular fa-clock text-cyan"></i>
              <span class="schedule-time-text">${timeLabel}</span>
              ${durationTag}
            </div>
            <div class="schedule-habit-title">
              <h4>${item.name}</h4>
              <span class="schedule-pill ${pillClass}">${item.schedule_time ?? "Anytime"}</span>
            </div>
          </div>
          <div class="schedule-actions-right" style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
            <button class="mark-btn ${isDone ? "done" : ""} schedule-mark-btn" data-id="${item.id}" title="${isDone ? "Mark Incomplete" : "Mark Completed"}">
              <i class="fa-solid ${isDone ? "fa-check" : "fa-circle"}"></i>
            </button>
            <button class="delete-habit-btn schedule-delete-btn" data-id="${item.id}" data-name="${item.name}" title="Delete Habit">
              <i class="fa-solid fa-trash-can"></i>
            </button>
          </div>
        </li>`;
    })
    .join("");

  // Schedule mark buttons
  list.querySelectorAll<HTMLButtonElement>(".schedule-mark-btn").forEach((btn) => {
    btn.addEventListener("click", async (e: MouseEvent): Promise<void> => {
      e.stopPropagation();
      const id = btn.dataset.id;
      btn.disabled = true;
      try {
        const markRes = await fetch(`/api/habits/${id}/mark`, { method: "POST" });
        if (markRes.ok) { await loadHabits(); await loadStats(); }
      } catch (err) { console.error(err); }
      finally { btn.disabled = false; }
    });
  });

  // Schedule delete buttons
  list.querySelectorAll<HTMLButtonElement>(".schedule-delete-btn").forEach((btn) => {
    btn.addEventListener("click", async (e: MouseEvent): Promise<void> => {
      e.stopPropagation();
      const id = btn.dataset.id;
      const name = btn.dataset.name ?? "habit";
      if (!confirm(`Are you sure you want to delete "${name}"?`)) return;
      btn.disabled = true;
      try {
        const delRes = await fetch(`/api/habits/${id}`, { method: "DELETE" });
        if (delRes.ok) { showNotification(`🗑️ Habit "${name}" deleted.`); await loadHabits(); await loadStats(); }
      } catch (err) { console.error(err); }
      finally { btn.disabled = false; }
    });
  });
}

// ────────────────────────────────────────────────
//  Notification Toast
// ────────────────────────────────────────────────

function showNotification(message: string): void {
  const toast = document.getElementById("toast-notification");
  const toastMsg = document.getElementById("toast-message");
  if (toast && toastMsg) {
    toastMsg.textContent = message;
    toast.style.display = "flex";
    setTimeout(() => { toast.style.display = "none"; }, 3500);
  }
}

function showComingSoon(message: string): void {
  showNotification(message);
}

function filterCategory(category: string): void {
  showNotification(`Filtering view for ${category}...`);
}

// ────────────────────────────────────────────────
//  Voice Tracker — Web Speech API
// ────────────────────────────────────────────────

interface SpeechResultItem {
  readonly transcript: string;
}
interface SpeechResultGroup {
  readonly 0: SpeechResultItem;
}
interface SpeechResultEventData extends Event {
  results: SpeechResultGroup[];
}
interface SpeechErrorEventData extends Event {
  error: string;
}
interface SpeechRecognitionInstance {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: (e: SpeechResultEventData) => void;
  onerror: (e: SpeechErrorEventData) => void;
  start(): void;
}
interface SpeechRecognitionCtor {
  new (): SpeechRecognitionInstance;
}

const _w = window as unknown as {
  SpeechRecognition?: SpeechRecognitionCtor;
  webkitSpeechRecognition?: SpeechRecognitionCtor;
  startVoiceTracker: () => void;
};

_w.startVoiceTracker = function (): void {
  const SpeechRecognition = _w.SpeechRecognition ?? _w.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    showNotification("🎙️ Voice Recognition requires Chrome or Edge browser.");
    return;
  }
  try {
    const recognition = new SpeechRecognition();
    recognition.lang = "en-US";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    showNotification("🎙️ Listening... Speak your habit (e.g. 'Read 20 pages')");

    recognition.onresult = async (event: SpeechResultEventData): Promise<void> => {
      const spokenText = event.results[0][0].transcript;
      showNotification(`✨ Spoken: "${spokenText}". Saving habit...`);
      try {
        const res = await fetch("/api/habits", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: spokenText, schedule_time: "Anytime" }),
        });
        if (res.ok) {
          showNotification(`🎉 Habit "${spokenText}" created via Voice Tracker!`);
          await loadHabits();
          await loadStats();
        }
      } catch (err) {
        console.error(err);
        showNotification("❌ Error saving voice habit.");
      }
    };

    recognition.onerror = (event: SpeechErrorEventData): void => {
      console.error("Speech error", event.error);
      if (event.error === "not-allowed")
        showNotification("⚠️ Microphone permission denied. Please allow microphone access!");
      else if (event.error === "no-speech")
        showNotification("🎙️ No speech detected. Click Voice Tracker again to retry!");
      else showNotification(`🎙️ Voice error: ${event.error}`);
    };

    recognition.start();
  } catch (e) {
    console.error(e);
    showNotification("🎙️ Could not start Voice Tracker.");
  }
};
