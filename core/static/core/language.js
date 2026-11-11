(() => {
    const GOOGLE_SCRIPT_ID = "sempulam-google-translate";
    // Limit the picker to languages used in India, plus English.
    const INDIA_LANGUAGE_CODES = "en,as,bn,bho,doi,gu,hi,kn,gom,mai,ml,mni-Mtei,mr,ne,or,pa,sa,sd,ta,te,ur";

    window.sempulamTranslateReady = () => {
        const host = document.getElementById("sempulam-translate-engine");
        if (!host || !window.google?.translate?.TranslateElement) return;
        new google.translate.TranslateElement({
            pageLanguage: "en",
            includedLanguages: INDIA_LANGUAGE_CODES,
            autoDisplay: false,
            layout: google.translate.TranslateElement.InlineLayout.SIMPLE
        }, host.id);

    };

    function addLanguageControl() {
        if (document.getElementById("sempulam-language-tools")) return;
        const bar = document.createElement("aside");
        bar.id = "sempulam-language-tools";
        bar.className = "language-tools";
        bar.setAttribute("aria-label", "Language and reading tools");
        bar.innerHTML = '<span class="language-tools-label">Language</span><div id="sempulam-translate-engine"></div><span class="language-tools-hint">Choose a language to translate this page. Machine translations may need review.</span>';

        const navActions = document.querySelector(".home-nav-actions");
        const workflowLinks = document.querySelector(".workflow-nav-links");
        const navTarget = navActions || workflowLinks;
        if (navTarget) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "home-language-button";
            button.setAttribute("aria-expanded", "false");
            button.setAttribute("aria-controls", bar.id);
            button.textContent = "Language";
            button.addEventListener("click", () => {
                const open = bar.classList.toggle("is-open");
                button.setAttribute("aria-expanded", String(open));
            });
            const loginLink = navActions?.querySelector(".login-btn");
            navTarget.insertBefore(button, loginLink || null);
            navTarget.appendChild(bar);
            bar.classList.add("language-tools-in-nav");
            if (workflowLinks) bar.classList.add("language-tools-workflow");
        } else {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "home-language-button language-tools-floating-trigger";
            button.textContent = "Language";
            button.setAttribute("aria-expanded", "false");
            button.setAttribute("aria-controls", bar.id);
            button.addEventListener("click", () => {
                const open = bar.classList.toggle("is-open");
                button.setAttribute("aria-expanded", String(open));
            });
            document.body.appendChild(button);
            document.body.appendChild(bar);
            bar.classList.add("language-tools-in-nav", "language-tools-floating");
        }

        const engine = bar.querySelector("#sempulam-translate-engine");
        const observer = new MutationObserver(() => {
            const select = engine.querySelector("select.goog-te-combo");
            if (!select) return;
            select.setAttribute("aria-label", "Translate page into");
            const saved = localStorage.getItem("sempulam-language");
            if (saved && INDIA_LANGUAGE_CODES.split(",").includes(saved) && saved !== "en") {
                select.value = saved;
                select.dispatchEvent(new Event("change"));
            } else if (saved && !INDIA_LANGUAGE_CODES.split(",").includes(saved)) {
                localStorage.removeItem("sempulam-language");
            }
            select.addEventListener("change", () => {
                if (INDIA_LANGUAGE_CODES.split(",").includes(select.value)) {
                    localStorage.setItem("sempulam-language", select.value);
                }
            });
            observer.disconnect();
        });
        observer.observe(engine, {childList: true, subtree: true});
        if (document.querySelector(".agreement-sheet, main.document")) addAgreementDownload(bar);

        const script = document.createElement("script");
        script.id = GOOGLE_SCRIPT_ID;
        script.src = "https://translate.google.com/translate_a/element.js?cb=sempulamTranslateReady";
        script.async = true;
        script.onerror = () => {
            bar.querySelector(".language-tools-hint").textContent = "Translation needs an internet connection.";
        };
        document.head.appendChild(script);
    }

    function addAgreementDownload(bar) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "translated-agreement-download";
        button.textContent = "Download this version";
        button.addEventListener("click", () => {
            const select = document.querySelector("#sempulam-translate-engine select.goog-te-combo");
            const language = select?.value || "en";
            const copy = document.documentElement.cloneNode(true);
            copy.lang = language;
            copy.querySelectorAll("#sempulam-language-tools, #google_translate_element, .goog-te-banner-frame, script").forEach(node => node.remove());
            const html = "<!doctype html>\n" + copy.outerHTML;
            const blob = new Blob([html], {type: "text/html;charset=utf-8"});
            const link = document.createElement("a");
            link.href = URL.createObjectURL(blob);
            link.download = `sempulam-agreement-${document.title.match(/\d+/)?.[0] || "copy"}-${language}.html`;
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        });
        bar.appendChild(button);
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", addLanguageControl);
    else addLanguageControl();
})();
