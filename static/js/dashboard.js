document.addEventListener('DOMContentLoaded', async () => {
    const habitsPromise = loadHabits();
    const statsPromise = loadStats();

    // Modal logic
    const modal = document.getElementById('add-modal');
    const openBtn = document.getElementById('open-add-modal');
    const closeBtn = document.getElementById('close-modal');
    const saveBtn = document.getElementById('save-habit-btn');

    if(openBtn) openBtn.addEventListener('click', () => modal.style.display = 'flex');
    if(closeBtn) closeBtn.addEventListener('click', () => modal.style.display = 'none');
    
    if(saveBtn) {
        saveBtn.addEventListener('click', async () => {
            const nameInput = document.getElementById('new-habit-name');
            const scheduleInput = document.getElementById('habit-schedule');
            const startInput = document.getElementById('work-start');
            const endInput = document.getElementById('work-end');
            
            const name = nameInput.value.trim();
            const schedule_time = scheduleInput ? scheduleInput.value : 'Anytime';
            const start_date = startInput && startInput.value ? startInput.value : null;
            const end_date = endInput && endInput.value ? endInput.value : null;
            
            if (!name) return;
            
            saveBtn.disabled = true;
            try {
                const res = await fetch('/api/habits', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, schedule_time, start_date, end_date })
                });
                if (res.ok) {
                    nameInput.value = '';
                    if(scheduleInput) scheduleInput.value = 'Anytime';
                    if(startInput) startInput.value = '';
                    if(endInput) endInput.value = '';
                    modal.style.display = 'none';
                    loadHabits();
                    loadStats();
                }
            } catch (e) {
                console.error(e);
            } finally {
                saveBtn.disabled = false;
            }
        });
    }

    const exportBtn = document.getElementById('export-btn');
    if(exportBtn) {
        exportBtn.addEventListener('click', (e) => {
            e.preventDefault();
            window.location.href = '/api/report';
        });
    }

    const closeToastBtn = document.getElementById('close-toast');
    if (closeToastBtn) {
        closeToastBtn.addEventListener('click', () => {
            document.getElementById('toast-notification').style.display = 'none';
        });
    }

    const habits = await habitsPromise;
    const stats = await statsPromise;

    if (habits && stats && habits.length > 0) {
        let isAnyCompletedToday = false;
        habits.forEach(h => { if (h.completed_today) isAnyCompletedToday = true; });
        
        if (!isAnyCompletedToday) {
            const toast = document.getElementById('toast-notification');
            const toastMsg = document.getElementById('toast-message');
            if (toast && toastMsg) {
                if (stats.current_streak > 0) {
                    toastMsg.textContent = `Don't break your ${stats.current_streak}-day streak! Mark a habit done. 🔥`;
                    toast.style.display = 'flex';
                } else if (stats.total_completed > 0) {
                    toastMsg.textContent = `Time to start a new streak! You got this! 🚀`;
                    toast.style.display = 'flex';
                }
            }
        }
    }
});

async function loadHabits() {
    const container = document.getElementById('habits-container');
    if(!container) return;
    
    try {
        const res = await fetch('/api/habits');
        if (!res.ok) throw new Error('Failed to fetch');
        const habits = await res.json();
        
        container.innerHTML = '';
        if (habits.length === 0) {
            container.innerHTML = '<p class="text-muted" style="text-align: center; padding: 2rem;">No habits yet. Click + to add one!</p>';
            return habits;
        }
        
        const observer = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if(entry.isIntersecting) {
                    entry.target.classList.add('in-view');
                }
            });
        }, { threshold: 0.1 });

        habits.forEach((habit, index) => {
            const div = document.createElement('div');
            div.className = 'habit-item scroll-animate';
            if (index < 5) {
                div.style.transitionDelay = `${index * 0.1}s`;
                setTimeout(() => div.classList.add('in-view'), 100);
            } else {
                observer.observe(div);
            }
            
            const isDone = habit.completed_today;
            
            const scheduleBadge = habit.schedule_time 
                ? `<span class="schedule-badge">${habit.schedule_time}</span>` 
                : '';
                
            let progressHtml = '';
            if (habit.progress !== undefined && habit.progress !== null) {
                progressHtml = `
                    <div style="margin-top: 15px; width: 100%;">
                        <div style="display: flex; justify-content: space-between; font-size: 0.9rem; color: var(--text-muted); margin-bottom: 8px;">
                            <span style="font-weight: 500; color: var(--text-main);">${habit.progress}% Completed</span>
                            <span style="color: var(--orange);">${habit.days_remaining} days remaining</span>
                        </div>
                        <div style="width: 100%; height: 8px; background: rgba(0,0,0,0.05); border-radius: 4px; overflow: hidden; position: relative;">
                            <div style="width: ${habit.progress}%; height: 100%; background: linear-gradient(90deg, var(--primary), var(--secondary), var(--purple)); border-radius: 4px; transition: width 1s cubic-bezier(0.16, 1, 0.3, 1);"></div>
                        </div>
                    </div>
                `;
            }
                
            div.innerHTML = `
                <div class="habit-info" style="flex: 1; padding-right: 30px; cursor: pointer;">
                    <div style="display: flex; align-items: center; margin-bottom: 8px;">
                        <h3 style="margin: 0; margin-right: 15px;">${habit.name}</h3>
                        ${scheduleBadge}
                    </div>
                    ${progressHtml}
                </div>
                <button class="mark-btn ${isDone ? 'done' : ''}" data-id="${habit.id}" style="flex-shrink: 0;">
                    <i class="fa-solid ${isDone ? 'fa-check' : 'fa-circle'}"></i>
                </button>
            `;
            
            div.querySelector('.habit-info').addEventListener('click', () => {
                window.location.href = '/habit/' + habit.id;
            });
            
            div.querySelector('.mark-btn').addEventListener('click', async (e) => {
                const btn = e.currentTarget;
                btn.disabled = true;
                const id = btn.dataset.id;
                
                try {
                    const markRes = await fetch(`/api/habits/${id}/mark`, { method: 'POST' });
                    if (markRes.ok) {
                        const data = await markRes.json();
                        if (data.completed) {
                            btn.classList.add('done');
                            btn.innerHTML = '<i class="fa-solid fa-check"></i>';
                        } else {
                            btn.classList.remove('done');
                            btn.innerHTML = '<i class="fa-solid fa-circle"></i>';
                        }
                        loadStats(); // Update stats
                    }
                } catch (err) {
                    console.error(err);
                } finally {
                    btn.disabled = false;
                }
            });
            
            container.appendChild(div);
        });
        return habits;
    } catch (e) {
        container.innerHTML = '<p class="text-red" style="text-align:center;">Error loading habits. Check Database connection.</p>';
        console.error(e);
        return null;
    }
}

let chartInstance = null;

async function loadStats() {
    try {
        const res = await fetch('/api/stats');
        if (!res.ok) return null;
        const stats = await res.json();
        if(stats.error) return null;
        
        // Animate count up
        animateValue("current-streak", 0, stats.current_streak, 1000, " days");
        animateValue("longest-streak", 0, stats.longest_streak, 1000, " days");
        animateValue("total-completed", 0, stats.total_completed, 1000, "");
        if(stats.consistency_score !== undefined) {
            animateValue("consistency-score", 0, stats.consistency_score, 1000, "%");
        }
        
        const aiBox = document.getElementById('ai-suggestion-text');
        if(aiBox) aiBox.textContent = stats.ai_suggestion;
        
        updateBadges(stats.longest_streak);
        updateChart(stats.weekly_progress);
        return stats;
        
    } catch (e) {
        console.error("Stats Error:", e);
        return null;
    }
}

function updateBadges(longestStreak) {
    if (longestStreak >= 7) document.getElementById('badge-7').classList.remove('locked');
    if (longestStreak >= 30) document.getElementById('badge-30').classList.remove('locked');
    if (longestStreak >= 100) document.getElementById('badge-100').classList.remove('locked');
}

function updateChart(progressData) {
    if(!progressData) return;
    const canvas = document.getElementById('progressChart');
    if(!canvas) return;
    const ctx = canvas.getContext('2d');
    const labels = progressData.map(d => d.date);
    const data = progressData.map(d => d.count);
    
    if (chartInstance) {
        chartInstance.data.labels = labels;
        chartInstance.data.datasets[0].data = data;
        chartInstance.update();
        return;
    }
    
    Chart.defaults.color = '#a0aec0';
    chartInstance = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: labels,
            datasets: [{
                label: 'Habits Completed',
                data: data,
                backgroundColor: 'rgba(0, 240, 255, 0.7)',
                borderColor: 'rgba(0, 240, 255, 1)',
                borderWidth: 1,
                borderRadius: 4
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                y: {
                    beginAtZero: true,
                    ticks: { stepSize: 1 }
                }
            },
            plugins: {
                legend: { display: false }
            }
        }
    });
}

function animateValue(id, start, end, duration, suffix) {
    if (start === end) {
        const el = document.getElementById(id);
        if(el) el.textContent = end + suffix;
        return;
    }
    const obj = document.getElementById(id);
    if(!obj) return;
    let startTimestamp = null;
    const step = (timestamp) => {
        if (!startTimestamp) startTimestamp = timestamp;
        const progress = Math.min((timestamp - startTimestamp) / duration, 1);
        obj.textContent = Math.floor(progress * (end - start) + start) + suffix;
        if (progress < 1) {
            window.requestAnimationFrame(step);
        }
    };
    window.requestAnimationFrame(step);
}
