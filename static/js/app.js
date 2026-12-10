/* Общие клиентские утилиты Easy Clean: CSRF-токен и экранирование. */
(function () {
    'use strict';

    function getCookie(name) {
        const match = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
        return match ? decodeURIComponent(match[1]) : null;
    }

    function escapeHtml(value) {
        if (value === null || value === undefined) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    // Доступно инлайн-скриптам шаблонов
    window.escapeHtml = escapeHtml;

    const token = getCookie('csrf_token');
    if (!token) return;

    function addTokenToForm(form) {
        if (!form || form.method.toLowerCase() !== 'post') return;
        if (form.querySelector('input[name="csrf_token"]')) return;
        const input = document.createElement('input');
        input.type = 'hidden';
        input.name = 'csrf_token';
        input.value = token;
        form.appendChild(input);
    }

    document.querySelectorAll('form').forEach(addTokenToForm);
    document.addEventListener('submit', function (event) {
        if (event.target && event.target.tagName === 'FORM') {
            addTokenToForm(event.target);
        }
    }, true);

    // fetch() в шаблонах
    if (window.fetch) {
        const nativeFetch = window.fetch.bind(window);
        window.fetch = function (input, init) {
            const options = init || {};
            const headers = new Headers(options.headers || {});
            headers.set('X-CSRF-Token', token);
            options.headers = headers;
            return nativeFetch(input, options);
        };
    }

    // jQuery AJAX
    function setupJQuery(jq) {
        jq.ajaxSetup({ headers: { 'X-CSRF-Token': token } });
    }
    if (window.jQuery) {
        setupJQuery(window.jQuery);
    } else {
        let attempts = 0;
        const timer = setInterval(function () {
            if (window.jQuery) {
                setupJQuery(window.jQuery);
                clearInterval(timer);
            } else if (++attempts > 100) {
                clearInterval(timer);
            }
        }, 50);
    }
})();
