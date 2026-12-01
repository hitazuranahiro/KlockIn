(() => {
    const openClass = 'oh-modal--show';
    const controls = 'button, a[href], input:not([type="hidden"]), select, textarea, [tabindex]';
    let active = null;

    function focusable(dialog) {
        return Array.from(dialog.querySelectorAll(controls)).filter(element =>
            element.tabIndex >= 0 && !element.matches(':disabled') &&
            !element.closest('[inert], [aria-hidden="true"]') &&
            element.getClientRects().length
        );
    }

    function focusDialog(dialog) {
        if (dialog.contains(document.activeElement)) return;
        const target = focusable(dialog)[0] || dialog;
        target.focus({preventScroll: true});
    }

    function watch(trigger, dialog) {
        const hidden = dialog.getAttribute('aria-hidden');
        const modal = dialog.getAttribute('aria-modal');
        const tabIndex = dialog.getAttribute('tabindex');
        dialog.setAttribute('tabindex', '-1');
        const observer = new MutationObserver(update);
        let opened = false;

        function restore(attribute, previous) {
            if (previous === null) dialog.removeAttribute(attribute);
            else dialog.setAttribute(attribute, previous);
        }

        function update() {
            if (dialog.classList.contains(openClass)) {
                if (opened) return;
                opened = true;
                dialog.setAttribute('aria-hidden', 'false');
                dialog.setAttribute('aria-modal', 'true');
                focusDialog(dialog);
            } else if (opened) {
                observer.disconnect();
                restore('aria-hidden', hidden);
                restore('aria-modal', modal);
                restore('tabindex', tabIndex);
                const restoreFocus = active?.dialog === dialog;
                if (restoreFocus) {
                    active = active.parent;
                    const target = trigger.isConnected ? trigger : Array.from(
                        document.querySelectorAll('[data-create-dialog-trigger]')
                    ).find(element =>
                        element.getAttribute('hx-get') === trigger.getAttribute('hx-get') &&
                        element.getClientRects().length
                    );
                    (target || document.getElementById('ohMainContent'))?.focus({preventScroll: true});
                }
            }
        }

        observer.observe(dialog, {attributes: true, attributeFilter: ['class']});
        update();
    }

    function activate(trigger, dialog) {
        if (!(trigger instanceof HTMLElement) || !dialog?.classList.contains('oh-modal')) return;
        if (active?.trigger === trigger && active.dialog === dialog) return;
        const parent = active?.dialog.contains(trigger) && active.dialog !== dialog ? active : null;
        active = {trigger, dialog, parent};
        watch(trigger, dialog);
    }

    document.addEventListener('click', event => {
        const trigger = event.target.closest?.('[data-create-dialog-trigger][data-target]');
        if (trigger) activate(trigger, document.getElementById(trigger.dataset.target.slice(1)));
    }, true);

    document.addEventListener('klockin:dialog-open', event => {
        activate(event.detail?.trigger, event.detail?.dialog);
    });

    document.addEventListener('htmx:afterSwap', event => {
        const dialog = active?.dialog;
        if (!dialog?.classList.contains(openClass) || !dialog.contains(event.detail.target)) return;
        if (document.activeElement === dialog) {
            (focusable(dialog)[0] || dialog).focus({preventScroll: true});
        } else {
            focusDialog(dialog);
        }
    });

    document.addEventListener('keydown', event => {
        const trigger = event.target.closest?.('[data-create-dialog-trigger][tabindex="0"]');
        if (trigger === event.target && !trigger.matches('button, a[href]') &&
            (event.key === 'Enter' || event.key === ' ')) {
            event.preventDefault();
            trigger.click();
            return;
        }
        const dialog = active?.dialog;
        if (!dialog?.classList.contains(openClass)) return;
        const openDialogs = document.querySelectorAll('.' + openClass);
        if (Array.from(openDialogs).some(open => open !== dialog && !open.contains(dialog))) return;
        if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            dialog.classList.remove(openClass);
        } else if (event.key === 'Tab') {
            const elements = focusable(dialog);
            const first = elements[0];
            const last = elements.at(-1);
            const current = document.activeElement;
            if (!first || !elements.includes(current) || current === (event.shiftKey ? first : last)) {
                event.preventDefault();
                (event.shiftKey ? last || dialog : first || dialog).focus({preventScroll: true});
            }
        }
    }, true);
})();
