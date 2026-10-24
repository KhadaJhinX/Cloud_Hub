/* =========================================================================
 * KJ云主机 · 前台交互脚本 (web/static/app.js)
 * 原生 JS，无依赖、无构建、IIFE 包裹。
 * 所有 querySelector 结果均判空；缺元素时静默跳过，控制台不报错。
 * ========================================================================= */
(function () {
  'use strict';

  /* ------------------------------------------------------------ 小工具 */
  function $(sel, root) {
    return (root || document).querySelector(sel);
  }

  function $$(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }

  function on(el, type, fn, opts) {
    if (el && el.addEventListener) {
      el.addEventListener(type, fn, opts || false);
    }
  }

  function reduceMotion() {
    try {
      return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    } catch (e) {
      return false;
    }
  }

  /* ------------------------------------------------- 1. 移动端导航开合 */
  function initNav() {
    var inner = $('.nav-inner');
    var links = $('.nav-links');
    var toggle = $('.nav-toggle');

    // 模板里没有 .nav-toggle 时按需注入一个（仅当存在可折叠的导航链接）
    if (!toggle && inner && links) {
      toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'nav-toggle';
      toggle.setAttribute('aria-label', '展开导航菜单');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.setAttribute('aria-controls', 'site-nav-links');
      toggle.appendChild(document.createElement('span'));
      links.id = links.id || 'site-nav-links';
      inner.appendChild(toggle);
    }
    if (!toggle) {
      return;
    }

    function close() {
      if (!document.body.classList.contains('nav-open')) {
        return;
      }
      document.body.classList.remove('nav-open');
      toggle.setAttribute('aria-expanded', 'false');
    }

    function open() {
      document.body.classList.add('nav-open');
      toggle.setAttribute('aria-expanded', 'true');
    }

    on(toggle, 'click', function (e) {
      e.preventDefault();
      if (document.body.classList.contains('nav-open')) {
        close();
      } else {
        open();
      }
    });

    // 点击导航链接后收起（锚点跳转在移动端尤其需要）
    if (links) {
      $$('a', links).forEach(function (a) {
        if (!a.getAttribute('href') || a.getAttribute('href').charAt(0) === '#') {
          return;
        }
        on(a, 'click', close);
      });
    }

    // 视口变宽时复位，避免桌面端残留下拉状态
    on(window, 'resize', function () {
      if (window.innerWidth > 860) {
        close();
      }
    });

    // Esc 关闭
    on(document, 'keydown', function (e) {
      if (e.key === 'Escape' || e.keyCode === 27) {
        close();
      }
    });
  }

  /* ----------------------------------------------- 2. 顶部用户下拉菜单 */
  function initUserMenu() {
    var account = $('.nav-account');
    var trigger = $('.nav-user');
    var menu = $('.nav-menu');
    if (!account || !menu) {
      return;
    }

    function setOpen(state) {
      if (state) {
        account.classList.add('is-open');
        if (trigger) {
          trigger.setAttribute('aria-expanded', 'true');
        }
      } else {
        account.classList.remove('is-open');
        if (trigger) {
          trigger.setAttribute('aria-expanded', 'false');
        }
      }
    }

    if (trigger) {
      trigger.setAttribute('aria-haspopup', 'true');
      trigger.setAttribute('aria-expanded', 'false');

      on(trigger, 'click', function (e) {
        var isOpen = account.classList.contains('is-open');
        // 触屏（无 hover）下首次点击只负责展开，桌面端保持原有跳转行为
        var noHover = false;
        try {
          noHover = !!(window.matchMedia && window.matchMedia('(hover: none)').matches);
        } catch (err) {
          noHover = false;
        }
        if (!isOpen) {
          e.preventDefault();
          setOpen(true);
        } else if (noHover) {
          e.preventDefault();
          setOpen(false);
        }
      });
    }

    on(account, 'mouseenter', function () {
      setOpen(true);
    });
    on(account, 'mouseleave', function () {
      setOpen(false);
    });

    // 点击页面其它位置关闭
    on(document, 'click', function (e) {
      if (!account.contains(e.target)) {
        setOpen(false);
      }
    });

    on(document, 'keydown', function (e) {
      if (e.key === 'Escape' || e.keyCode === 27) {
        setOpen(false);
      }
    });
  }

  /* ------------------------------------------------ 3. flash 提示自动淡出 */
  function initFlash() {
    var items = $$('.flash');
    if (!items.length) {
      return;
    }
    items.forEach(function (el, i) {
      var delay = 5000 + i * 240;
      window.setTimeout(function () {
        el.classList.add('is-out');
        window.setTimeout(function () {
          if (el.parentNode) {
            el.parentNode.removeChild(el);
          }
        }, 420);
      }, delay);
    });
  }

  /* --------------------------------------------- 4. data-confirm 二次确认 */
  function initConfirm() {
    var nodes = $$('[data-confirm]');
    if (!nodes.length) {
      return;
    }
    nodes.forEach(function (el) {
      on(el, 'click', function (e) {
        var text = el.getAttribute('data-confirm') || '确认执行此操作？';
        if (!window.confirm(text)) {
          e.preventDefault();
          e.stopPropagation();
          return false;
        }
        return true;
      });
    });
  }

  /* ------------------------------------------------------- 5. 复制到剪贴板 */
  function copyText(text) {
    if (!text) {
      return Promise.resolve(false);
    }
    if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () {
        return true;
      }).catch(function () {
        return legacyCopy(text);
      });
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', 'readonly');
    ta.style.position = 'fixed';
    ta.style.top = '-1000px';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    var ok = false;
    try {
      ta.select();
      ta.setSelectionRange(0, ta.value.length);
      ok = document.execCommand('copy');
    } catch (e) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function initCopy() {
    var triggers = $$('[data-copy]');
    if (!triggers.length) {
      return;
    }
    triggers.forEach(function (btn) {
      var timer = null;
      on(btn, 'click', function (e) {
        e.preventDefault();
        var raw = btn.getAttribute('data-copy');
        var text = '';
        if (raw === '' || raw === 'self') {
          var codeEl = document.getElementById('invite-code');
          text = codeEl ? (codeEl.textContent || '').trim() : '';
          if (!text) {
            text = (btn.textContent || '').trim();
          }
        } else {
          text = raw.trim();
        }
        copyText(text).then(function (ok) {
          if (!ok) {
            return;
          }
          var prev = btn.getAttribute('data-label');
          if (prev === null) {
            prev = btn.textContent;
            btn.setAttribute('data-label', prev);
          }
          btn.textContent = '已复制';
          btn.classList.add('is-copied');
          if (timer) {
            window.clearTimeout(timer);
          }
          timer = window.setTimeout(function () {
            btn.textContent = btn.getAttribute('data-label') || prev;
            btn.classList.remove('is-copied');
            timer = null;
          }, 1500);
        });
      });
    });
  }

  /* --------------------------------------------------------- 6. 平滑滚动 */
  function initSmoothScroll() {
    var header = $('.nav') || $('.site-head');
    var offset = header ? header.offsetHeight + 8 : 0;
    var links = $$('a[href^="#"]');
    if (!links.length) {
      return;
    }
    links.forEach(function (a) {
      on(a, 'click', function (e) {
        var href = a.getAttribute('href') || '';
        if (href === '#' || href === '#top') {
          e.preventDefault();
          window.scrollTo({ top: 0, behavior: reduceMotion() ? 'auto' : 'smooth' });
          return;
        }
        var id = href.slice(1);
        var target = null;
        try {
          target = document.getElementById(id) || document.querySelector('[name="' + id + '"]');
        } catch (err) {
          target = null;
        }
        if (!target) {
          return;
        }
        e.preventDefault();
        var top = target.getBoundingClientRect().top + window.pageYOffset - offset;
        window.scrollTo({ top: top < 0 ? 0 : top, behavior: reduceMotion() ? 'auto' : 'smooth' });
        if (history.replaceState) {
          history.replaceState(null, '', href);
        }
      });
    });
  }

  /* --------------------------------------------------- 7. 数字滚动动画 */
  var NUM_RE = /^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$/;

  function parseNumber(text) {
    var m = NUM_RE.exec(String(text || '').trim());
    if (!m) {
      return null;
    }
    var numText = m[2];
    var decimals = 0;
    var dot = numText.indexOf('.');
    if (dot >= 0) {
      decimals = numText.length - dot - 1;
    }
    var value = parseFloat(numText.replace(/,/g, ''));
    if (!isFinite(value)) {
      return null;
    }
    return {
      prefix: m[1] || '',
      suffix: m[3] || '',
      value: value,
      decimals: decimals,
      thousands: numText.indexOf(',') >= 0
    };
  }

  function formatNumber(n, info) {
    var out = n.toFixed(info.decimals);
    if (info.thousands) {
      var parts = out.split('.');
      parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
      out = parts.join('.');
    }
    return info.prefix + out + info.suffix;
  }

  function countUp(el) {
    if (!el || el.getAttribute('data-counted') === '1') {
      return;
    }
    var info = parseNumber(el.textContent);
    if (!info || info.value === 0) {
      el.setAttribute('data-counted', '1');
      return;
    }
    el.setAttribute('data-counted', '1');
    if (reduceMotion()) {
      return;
    }
    var duration = 900;
    var start = null;
    var target = info.value;

    function step(ts) {
      if (start === null) {
        start = ts;
      }
      var p = (ts - start) / duration;
      if (p > 1) {
        p = 1;
      }
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = formatNumber(target * eased, info);
      if (p < 1) {
        window.requestAnimationFrame(step);
      } else {
        el.textContent = formatNumber(target, info);
      }
    }

    el.textContent = formatNumber(0, info);
    if (window.requestAnimationFrame) {
      window.requestAnimationFrame(step);
    } else {
      el.textContent = formatNumber(target, info);
    }
  }

  function initCounters() {
    var nodes = $$('.stat-value, .hero-stats strong');
    if (!nodes.length) {
      return;
    }
    if (!('IntersectionObserver' in window)) {
      nodes.forEach(countUp);
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          countUp(entry.target);
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.25 });
    nodes.forEach(function (n) {
      io.observe(n);
    });
  }

  /* ----------------------------------------------- 8. 表单防重复提交 */
  function initForms() {
    var forms = $$('form');
    if (!forms.length) {
      return;
    }

    forms.forEach(function (form) {
      on(form, 'submit', function (e) {
        if (form.getAttribute('data-no-lock') !== null) {
          return;
        }
        if (form.getAttribute('data-submitting') === '1') {
          e.preventDefault();
          return;
        }

        var btn = e.submitter || $('button[type="submit"], input[type="submit"]', form);
        if (!btn) {
          return;
        }
        if (btn.disabled) {
          e.preventDefault();
          return;
        }

        // 被 disable 的按钮不会提交自身 name/value，这里补一个同值隐藏域
        var name = btn.getAttribute('name');
        var value = btn.getAttribute('value');
        if (name) {
          var hidden = document.createElement('input');
          hidden.type = 'hidden';
          hidden.name = name;
          hidden.value = value === null ? '' : value;
          hidden.setAttribute('data-lock-added', '1');
          form.appendChild(hidden);
        }

        form.setAttribute('data-submitting', '1');
        btn.classList.add('is-loading');
        btn.setAttribute('aria-busy', 'true');
      });
    });

    on(window, 'pageshow', function () {
      $$('form[data-submitting="1"]').forEach(function (form) {
        form.removeAttribute('data-submitting');
        $$('.is-loading', form).forEach(function (b) {
          b.classList.remove('is-loading');
          b.removeAttribute('aria-busy');
        });
        $$('input[type="hidden"]', form).forEach(function (h) {
          if (h.getAttribute('data-lock-added') === '1') {
            h.parentNode.removeChild(h);
          }
        });
      });
    });
  }

  /* --------------------------------------- 9. 结算页时长/价格联动（兜底） */
  function initCheckoutMonths() {
    var sel = document.querySelector('[name="months"]');
    var total = document.getElementById('sum-total');
    var label = document.getElementById('sum-months');
    if (!sel || !total || !label) {
      return; // 模板内联脚本已处理，这里不重复绑定
    }
  }

  /* ------------------------------------------------------------- 启动 */
  function boot() {
    initNav();
    initUserMenu();
    initFlash();
    initConfirm();
    initCopy();
    initSmoothScroll();
    initCounters();
    initForms();
    initCheckoutMonths();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, false);
  } else {
    boot();
  }
})();