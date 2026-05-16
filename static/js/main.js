document.addEventListener('DOMContentLoaded', () => {
    // Basic date formatting
    const dateElement = document.getElementById('current-date');
    if (dateElement) {
        const options = { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' };
        dateElement.textContent = new Date().toLocaleDateString('en-US', options);
    }

    // Intersection Observer for scroll animations
    const observerOptions = {
        root: null,
        rootMargin: '0px',
        threshold: 0.1
    };

    const observer = new IntersectionObserver((entries, observer) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('in-view');
                observer.unobserve(entry.target); // Optional: animate only once
            }
        });
    }, observerOptions);

    const animatedElements = document.querySelectorAll('.scroll-animate');
    animatedElements.forEach(el => observer.observe(el));

    // Initialize particles.js if present
    if (typeof particlesJS !== 'undefined' && document.getElementById('particles-js')) {
        particlesJS('particles-js', {
            "particles": {
                "number": {"value": 120, "density": {"enable": true, "value_area": 800}},
                "color": {"value": ["#4f46e5", "#ec4899", "#2563eb", "#d97706", "#059669"]},
                "shape": {"type": "circle", "stroke": {"width": 0, "color": "#000000"}},
                "opacity": {"value": 0.6, "random": true, "anim": {"enable": true, "speed": 1, "opacity_min": 0.2, "sync": false}},
                "size": {"value": 5, "random": true, "anim": {"enable": true, "speed": 2, "size_min": 0.2, "sync": false}},
                "line_linked": {"enable": true, "distance": 150, "color": "#4f46e5", "opacity": 0.3, "width": 1.5},
                "move": {"enable": true, "speed": 2.5, "direction": "none", "random": true, "straight": false, "out_mode": "out", "bounce": false}
            },
            "interactivity": {
                "detect_on": "canvas",
                "events": {
                    "onhover": {"enable": true, "mode": "grab"},
                    "onclick": {"enable": true, "mode": "push"},
                    "resize": true
                },
                "modes": {
                    "grab": {"distance": 180, "line_linked": {"opacity": 0.6}},
                    "push": {"particles_nb": 6}
                }
            },
            "retina_detect": true
        });
    }
});
