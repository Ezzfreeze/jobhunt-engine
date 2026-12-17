(() => {
  const $ = id => document.getElementById(id),
    el = (tag, cls, text) => {
      const n = document.createElement(tag);
      n.className = cls;
      if (text != null) n.textContent = text;
      return n
    };
  const {
    roles,
    first,
    records
  } = JSON.parse($('studio-data').textContent), classic = $('classic'), table = classic.querySelector('.jobs'), open = table.closest('.panel'), apps = classic.querySelector('.panel:last-child');
  const rows = [...table.querySelectorAll('tr[data-job]')],
    filters = open.querySelector('.ph'),
    modes = ['today', 'discover', 'pipeline'],
    stages = ['Ready for you to submit', 'Applied', 'Interview', 'Offer'];
  let selected = roles.findIndex(j => j.id === new URLSearchParams(location.search).get('job')),
    compact = false,
    dragging = null;

  const isRead = i => !rows[i] || rows[i].dataset.read !== '0';

  function button(label, fn, cls = 'btn') {
    const b = el('button', cls, label);
    b.type = 'button';
    b.onclick = fn;
    return b
  }

  function link(label, url) {
    const a = el('a', 'jh-link', label);
    a.href = url;
    return a
  }

  function mark(j) {
    const name = j.company || 'Company';
    const m = el('span', 'jh-mark', name.split(/\s+/).slice(0, 2).map(x => x[0]).join('').toUpperCase());
    m.style.background = ['#17564a', '#704582', '#215877', '#a44b32', '#393366'][name.charCodeAt(0) % 5];
    return m
  }

  function updateFilterCount() {
    const label = $('discover-count');
    if (!label) return;
    const hidden = filters.querySelector('.fbtn.on')?.dataset.f === 'flagged';
    if (hidden) {
      label.textContent = `${$('hidden-roles')?.querySelectorAll('.flagged-list li').length || 0} hidden`;
      return
    }
    label.textContent = `${$('match-list').querySelectorAll('.match').length} shown`;
  }

  function setFilter(key) {
    filters.querySelector(`.fbtn[data-f="${key}"]`)?.click();
    read();
  }
  async function post(data, b) {
    b.disabled = true;
    try {
      const res = await fetch('/action', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Legwork-Token': document.querySelector('meta[name="pipeline-token"]').content
        },
        body: JSON.stringify(data)
      });
      const r = await res.json();
      if (!r.ok) throw Error(r.error || 'Unable to update');
      return true
    } catch (e) {
      toast(e.message);
      return false
    } finally {
      b.disabled = false
    }
  }

  function save(j) {
    const b = button(j.saved ? '✓ Saved' : 'Save', async () => {
      if (await post({
          action: 'save_job',
          job_id: j.id,
          saved: !j.saved
        }, b)) {
        j.saved = !j.saved;
        today();
        read();
        board();
        toast(j.saved ? 'Saved to pipeline' : 'Removed from saved')
      }
    });
    b.setAttribute('aria-label', (j.saved ? 'Unsave ' : 'Save ') + j.title);
    b.setAttribute('aria-pressed', j.saved);
    return b
  }

  function pick(i) {
    selected = i;
    compact = false;
    if (rows[i].hidden) {
      $('q').value = '';
      if ($('ronly')) $('ronly').checked = false;
      const allSeg = document.querySelector('[data-rs=all]');
      if (allSeg) allSeg.click();
      filters.querySelector('[data-f=all]').click()
    }
    location.hash = 'discover';
    route();
    if (innerWidth < 801) $('job-reader').scrollIntoView()
  }

  function choice(j, i, home) {
    const wrap = el('div', 'match' + (!home && selected === i ? ' chosen' : ''));
    const b = button('', () => pick(i), 'choose');
    const text = el('span', 'jh-info');
    const title = el('b', '', j.title || 'Role');
    title.title = j.title || 'Role';
    text.append(title, el('span', 'jh-meta', [j.company, j.workstyle, j.pay].filter(Boolean).join(' · ')));
    const likelihood = j.likelihood == null ? '' : (home
      ? (j.is_read ? `${j.likelihood}% likely` : `est. ${j.likelihood}%`)
      : `${j.likelihood}%`);
    const score = el('span', home ? 'score-badge' : 'discover-score');
    if (likelihood) {
      score.append(el('span', 'discover-score-value', likelihood));
      if (!home) {
        const bar = el('span', 'discover-score-bar');
        bar.append(el('span', 'discover-score-fill'));
        bar.firstChild.style.width = `${Math.max(0, Math.min(100, Number(j.likelihood) || 0))}%`;
        score.append(bar);
      }
      score.title = j.is_read ? 'Likelihood from the full advert read' : 'Estimated likelihood — advert not read yet';
    }
    if (home) b.append(mark(j), text, score);
    else b.append(text, score);
    if (!isRead(i)) {      // keyword matches are estimates until a person or AI reads the advert
      const chip = rows[i].querySelector('.tg.unread');
      const u = el('span', 'jh-unread', 'not read yet');
      u.title = chip ? chip.title : "Estimated from keywords — the advert hasn't been read yet";
      text.append(u)
    }
    wrap.append(b);
    if (home) wrap.append(save(j));
    const nope = el('button', 'btn xs icon ghost nfm jh-nfm', '⊘');   // reuses the board's "Not for me" popup
    nope.type = 'button';
    nope.dataset.job = j.id;
    nope.dataset.title = j.title || '';
    nope.title = 'Not for me - take it off the board and say why';
    nope.setAttribute('aria-label', 'Not for me');
    wrap.append(nope);
    return wrap
  }

  function updateHero() {
    const now = new Date();
    const hour = now.getHours();
    const period = hour < 5 || hour >= 22 ? 'night' : hour < 7 ? 'dawn' : hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening';
    const copy = period === 'night'
      ? hour >= 22 ? 'Late one - the board will still be here in the morning.' : 'A quiet moment to plan for tomorrow.'
      : period === 'dawn' ? 'A gentle start before the day begins.'
      : period === 'morning' ? 'A fresh start for the roles ahead.'
      : period === 'afternoon' ? 'Take the next step at your own pace.'
      : 'Wind down with a clear view of what is next.';
    const greeting = period === 'night' ? 'Late night' : period === 'dawn' ? 'Good morning' : 'Good ' + period;
    $('greeting').textContent = greeting + (first ? ', ' + first + '.' : '.');
    $('jh-welcome').textContent = copy;
    $('jh-summary').dataset.hasParts = '1';
    document.querySelector('.coastal').dataset.timePeriod = period;
    document.documentElement.dataset.heroPeriod = period;
    $('jh-date').textContent = now.toLocaleDateString('en-GB', {
      weekday: 'long', day: 'numeric', month: 'long'
    });
  }

  function updateHeroAtNextHour() {
    clearTimeout(window.__legworkHeroTimer);
    const now = new Date();
    const nextHour = new Date(now);
    nextHour.setHours(now.getHours() + 1, 0, 0, 25);
    window.__legworkHeroTimer = setTimeout(() => {
      updateHero();
      updateHeroAtNextHour();
    }, Math.max(1000, nextHour.getTime() - now.getTime()));
  }

  function today() {
    updateHero();
    updateHeroAtNextHour();
    const live = roles.filter((j, i) => rows[i].isConnected);
    // Same bands as score.likelihood_sort_key: strong reads, then unread estimates, then weak reads.
    const band = j => j.is_read ? ((j.likelihood ?? -1) >= 40 ? 0 : 2) : 1;
    const matches = [...live].sort((a, b) => band(a) - band(b) || (b.likelihood ?? -1) - (a.likelihood ?? -1) ||
      Number(rows[roles.indexOf(b)].dataset.rank || 0) - Number(rows[roles.indexOf(a)].dataset.rank || 0));
    const badge = document.querySelector('.jh-total');
    if (badge) badge.textContent = matches.length;
    const openLine = `${matches.length} open roles · ${matches.filter(j=>j.saved).length} saved`;
    $('jh-open').textContent = ($('jh-summary').dataset.hasParts === '1' ? ' · ' : '') + openLine;
    const top = $('top-roles');
    top.replaceChildren(...matches.slice(0, 5).map(j => choice(j, roles.indexOf(j), true)));
    if (!matches.length) top.append(link('Check your job sources →', '/automations'));
    const tasks = $('next-actions');
    tasks.replaceChildren();
    const ready = document.querySelector('#ready-submit .rs-item');
    if (ready) tasks.append(link('Review filled form · ' + (ready.querySelector('strong')?.textContent || 'Ready to submit') + ' →', '#today'));
    // One line for recent email confirmations, naming the companies (not one bare line per application).
    const since = new Date(Date.now() - 2 * 864e5).toISOString().slice(0, 10);
    const confirmed = records.filter(a => a.stage === 'applied' && a.confirmation_at && a.confirmation_at.slice(0, 10) >= since);
    if (confirmed.length) {
      const names = [...new Set(confirmed.map(a => a.company || a.title || 'Role'))];
      const shown = names.slice(0, 3).join(', ') + (names.length > 3 ? ' +' + (names.length - 3) + ' more' : '');
      const line = link('Applied · ' + shown + ' (confirmed by email) →', '#pipeline');
      line.title = confirmed.map(a => (a.company || a.title) + ' - ' + (a.confirmation_source || 'email') + ' ' +
                                     a.confirmation_at.slice(0, 10)).join(' · ');
      tasks.append(line);
    }
    for (const a of records.filter(a => ['interview', 'screening', 'assessment'].includes(a.stage) && a.app_id).slice(0, 2)) tasks.append(link('Prepare for ' + a.stage + ' · ' + (a.company || a.title) + ' →', '/prep/' + a.app_id));
    if (records.some(a => ['interview', 'screening', 'assessment'].includes(a.stage) && a.app_id)) tasks.append(link('All interview prep →', '/prep'));
    tasks.append(link('Review your saved roles →', '#pipeline'), link('Design your CV →', '/cv-studio'));
    const run = classic.querySelector('[data-run=advert_read]');
    tasks.append(button('Read new adverts now →', () => run.click(), 'jh-link'))
  }

  function read() {
    const list = $('match-list'),
      r = $('job-reader');
    const quick = document.querySelector('.discover-quickfilters');
    const toolbarMain = document.querySelector('.discover-toolbar-main');
    if (!compact && (!quick || !toolbarMain)) return;
    if (!compact) {
      if ($('filter-host').firstElementChild !== filters) $('filter-host').replaceChildren(filters);
      quick.replaceChildren();
      const search = document.querySelector('#filter-host #q') || document.querySelector('.discover-toolbar-main #q');
      if (search && search.parentElement !== toolbarMain) toolbarMain.append(search);
      const segments = document.querySelector('#filter-host .rseg') || document.querySelector('.discover-toolbar-main .rseg');
      if (segments && search && segments.parentElement !== toolbarMain) toolbarMain.insertBefore(segments, search);
      if (search && !search.dataset.readerBound) {
        search.addEventListener('input', () => queueMicrotask(read));
        search.dataset.readerBound = '1'
      }
      if (segments && !segments.dataset.readerBound) {
        segments.addEventListener('click', () => queueMicrotask(read));
        segments.dataset.readerBound = '1'
      }
      const count = filters.querySelector('#cnt');
      if (count) count.hidden = true;
      filters.querySelector('h2')?.remove();
      filters.querySelectorAll('.fg .fbtn').forEach(b => {
        const chip = button(b.textContent.replace(/\s+\(\d+\)$/, ''), () => setFilter(b.dataset.f), 'quick-filter');
        chip.setAttribute('aria-pressed', b.classList.contains('on') ? 'true' : 'false');
        chip.dataset.filter = b.dataset.f;
        quick.append(chip)
      });
      const activeFilter = filters.querySelector('.fbtn.on')?.dataset.f;
      quick.querySelectorAll('.quick-filter').forEach(chip => {
        chip.onclick = () => setFilter(chip.dataset.filter);
        chip.setAttribute('aria-pressed', chip.dataset.filter === activeFilter ? 'true' : 'false')
      })
    }
    const on = filters.querySelector('.fbtn.on'), flaggedPanel = $('hidden-roles');
    if (on && on.dataset.f === 'flagged') {
      list.replaceChildren(el('p', 'jh-meta', 'Hidden roles and off-target titles, including roles not in the open list.'));
      if (flaggedPanel) {
        flaggedPanel.hidden = false;
        r.replaceChildren(flaggedPanel)
      } else r.replaceChildren(el('p', '', 'Nothing flagged.'));
      updateFilterCount();
      return
    }
    if (flaggedPanel) flaggedPanel.hidden = true;
    const visible = rows.map((x, i) => i).filter(i => rows[i].isConnected && !rows[i].hidden);
    if (!visible.includes(selected)) selected = visible[0];
    list.replaceChildren(...visible.map(i => choice(roles[i], i, false)));
    updateFilterCount();
    r.replaceChildren();
    if (!visible.length) {
      r.append(el('p', '', 'No matching roles. Try clearing a filter or changing the search.'));
      return
    }
    const j = roles[selected],
      row = rows[selected];
    if (r.dataset.selected !== j.id) {
      r.scrollTop = 0;
      r.dataset.selected = j.id
    }
    const head = el('div', 'reader-head');
    const identity = el('div', 'reader-identity');
    const titleBlock = el('div', 'reader-title-block');
    const title = el('h2', '', j.title);
    title.title = j.title || '';
    titleBlock.append(title);
    const info = el('p', 'reader-meta', [j.company, j.location, j.workstyle, j.pay].filter(Boolean).join(' · '));
    if (info.textContent) titleBlock.append(info);
    identity.append(mark(j), titleBlock);
    const headerControls = el('div', 'reader-controls');
    headerControls.append(save(j));
    head.append(identity, headerControls);

    const factors = j.ranking_factors || {};
    const factorText = `Ranking factors: fit ${factors.fit || 0} · pay ${factors.money || 0} · location ${factors.location || 0} · speed ${factors.speed || 0} · track ${factors.track_bonus || 0} · freshness ${factors.fresh || 0}`;
    const rp = j.rp;
    const fit = el('section', 'reader-fit');
    const fitLabel = el('div', 'section-label', 'How you fit');
    fit.append(fitLabel);

    const likelihood = j.likelihood == null ? '—' : (j.is_read ? `${j.likelihood}% likely` : `est. ${j.likelihood}%`);
    const scoreLine = el('div', 'reader-score-line');
    const headline = el('strong', 'reader-score', likelihood);
    if (!j.is_read) headline.title = 'Estimated likelihood — advert not read yet';
    else headline.title = 'Likelihood based on the read advert' + (j.track_record_adjusted != null ? ' and your track record' : '');
    const whyText = rp ? rp.reason_line : [j.why, factorText].filter(Boolean).join(' · ');
    if (whyText) scoreLine.append(headline, el('span', 'reader-why', whyText));
    else scoreLine.append(headline);
    fit.append(scoreLine);
    // How the number was reached lives in the one Details disclosure below, and in the hover title.
    const scoreNote = rp && rp.adjusted ? `AI read ${rp.raw}% · adjusted to ${rp.shown}% from your track record`
      : (!j.is_read ? 'Estimate from keywords until the advert is read' : '');
    if (scoreNote) headline.title = scoreNote;
    fit.append(el('hr', 'reader-rule'));

    if (rp) {
      if (rp.red_flags && rp.red_flags.length) {
        const warning = el('p', 'reader-warning');
        const warningGlyph = el('span', 'warning-icon');
        warningGlyph.setAttribute('aria-hidden', 'true');
        warning.append(warningGlyph, el('span', '', rp.red_flags.join(' · ')));
        warning.setAttribute('aria-label', 'Warning: ' + rp.red_flags.join('; '));
        titleBlock.append(warning)
      }
      const fitColumns = el('div', 'fit-columns');
      const group = (label, items, kind) => {
        const column = el('section', 'fit-column fit-' + kind);
        column.append(el('h3', 'section-label', label));
        if (!items || !items.length) {
          column.append(el('p', 'fit-empty', kind === 'gap' ? 'No specific gaps identified' : 'No strengths listed'));
          return column;
        }
        const list = el('ul', 'fit-list');
        const more = button('', () => render(more.getAttribute('aria-expanded') !== 'true'), 'jh-more-toggle fit-more');
        const line = item => {
          const li = el('li', 'fit-item' + (item.desirable ? ' is-desirable' : ''));
          li.title = item.title || item.text;
          li.append(el('span', 'fit-dot'), el('span', 'fit-copy', item.text));
          if (item.desirable) li.append(el('span', 'fit-suffix', 'nice to have'));
          const extra = (item.title && item.title !== item.text) || item.evidence;
          if (extra) {
            const full = el('span', 'fit-evidence', item.title || item.evidence);
            full.hidden = true;
            li.append(full);
            li.tabIndex = 0;
            li.setAttribute('aria-expanded', 'false');
            const toggle = () => {
              const open = li.getAttribute('aria-expanded') !== 'true';
              li.setAttribute('aria-expanded', String(open));
              li.classList.toggle('is-expanded', open);
              full.hidden = !open
            };
            li.addEventListener('click', toggle);
            li.addEventListener('keydown', ev => {
              if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggle() }
            })
          }
          return li
        };
        const render = expanded => {
          list.replaceChildren(...(expanded ? items : items.slice(0, 3)).map(line));
          more.hidden = items.length <= 3;
          more.textContent = expanded ? 'Show fewer' : `Show all ${items.length}`;
          more.setAttribute('aria-expanded', String(expanded))
        };
        render(false);
        column.append(list, more);
        return column
      };
      fitColumns.append(group('Strengths', rp.haves, 'have'), group('Gaps', rp.gaps, 'gap'));
      fit.append(fitColumns);
      const det = el('details', 'reader-details');
      det.append(el('summary', '', 'Details'));
      if (scoreNote) det.append(el('p', 'jh-raw', scoreNote));
      if (rp.details) det.append(el('p', 'jh-raw', rp.details));
      det.append(el('p', 'jh-raw', factorText));
      fit.append(det)
    }
    r.append(head, fit);
    const actions = el('div', 'jh-tools');
    const more = el('details', 'jh-action-more'), secondary = el('div', 'jh-more-list');
    more.append(el('summary', 'btn', 'More'), secondary);
    let primary = null, notForMe = null;
    for (const [selector, label] of [
        ['.applyslot', 'Application'],
        ['.cvslot', 'CV'],
        ['.coverslot', 'Cover letter'],
        ['.qslot', 'Queue'],
        ['.askrow', 'Ask AI'],
        ['.acts > a', 'Open advert'],
        ['.nfm', 'Not for me']
      ]) {
      const src = row.querySelector(selector);
      if (!src) continue;
      const control = src.matches('.btn') ? src : src.querySelector('.btn');
      if (!control) continue;
      const action = control.cloneNode(true);
      action.className = 'btn';
      action.textContent = control.classList.contains('busy') ? control.title : control.classList.contains('done') ? 'Open ' + label : label === 'Application' ? 'Prepare application' : label;
      action.removeAttribute('data-askjob');
      if (label === 'Queue') action.textContent = control.dataset.queued === '1' ? 'Queued (remove)' : 'Queue to apply';
      if (selector === '.nfm') action.classList.add('nfm');
      else if (!action.matches('a')) action.onclick = () => {
        control.click();
        action.disabled = control.disabled
      };
      // one primary next step (the application when there is one), "Not for me" kept apart, the rest under More
      if (label === 'Not for me') notForMe = action;
      else if (!primary) {
        action.classList.add('primary');
        primary = action;
      } else secondary.append(action)
    }
    if (primary) actions.append(primary);
    if (secondary.querySelector('button,a')) actions.append(more);
    if (notForMe) {
      notForMe.classList.add('jh-secondary-action');
      actions.append(notForMe);
    }
    const descEl = el('p', 'jh-copy', j.description !== undefined ? (j.description || 'Open the advert for the full description.') : j.has_desc ? 'Loading role overview…' : 'Open the advert for the full description.');
    r.append(actions, el('h3', '', 'Role overview'), descEl);
    if (j.description === undefined && j.has_desc && j.id) {
      fetch('/job-desc/' + encodeURIComponent(j.id), {
        cache: 'no-store'
      }).then(res => res.ok ? res.json() : null).then(d => {
        j.description = (d && d.description) || '';
        if (r.dataset.selected === j.id && descEl.isConnected) descEl.textContent = j.description || 'Open the advert for the full description.'
      }).catch(() => {
        if (r.dataset.selected === j.id && descEl.isConnected) descEl.textContent = 'Open the advert for the full description.'
      })
    }
  }

  function transitions(j) {
    if (j.stage === 'saved' || j.stage === 'prepared') return ['applied'];
    if (['applied', 'ack', 'acknowledged', 'screening', 'assessment', 'progress'].includes(j.stage)) return ['interview', 'offer'];
    return j.stage === 'interview' ? ['offer'] : []
  }

  function manage(j, target) {
    const d = $('stage-editor'),
      body = $('stage-body');
    body.replaceChildren(el('h2', '', j.title), el('p', '', j.company + ' · ' + j.stage));
    if (j.id) body.append(button('View role', () => {
      d.close();
      pick(roles.findIndex(x => x.id === j.id))
    }), button('Remove from saved', async ev => {
      if (await post({
          action: 'save_job',
          job_id: j.id,
          saved: false
        }, ev.currentTarget)) {
        roles.find(x => x.id === j.id).saved = false;
        d.close();
        today();
        board()
      }
    }));
    if (j.app_id) body.append(link('Interview prep →', '/prep/' + j.app_id));
    for (const next of transitions(j)) {
      if (target && next !== target) continue;
      const b = button(next === 'applied' ? 'I submitted it' : 'Record ' + next, async () => {
        if (!confirm(next === 'applied' ? 'Confirm you have already submitted this application. This only updates your records.' : 'Record ' + next + ' for ' + j.company + '? This advances the application.')) return;
        if (await post({
            action: 'pipeline_stage',
            job_id: j.job_id || j.id,
            app_id: j.app_id,
            stage: next,
            from_stage: j.stage
          }, b)) location.reload()
      });
      body.append(b)
    }
    if (!d.open) d.showModal()
  }

  function board() {
    const lanes = $('lanes'),
      totals = $('totals');
    lanes.replaceChildren();
    totals.replaceChildren();
    const groups = [roles.filter((j, i) => j.saved && rows[i].isConnected).map(j => ({
        ...j,
        stage: 'saved'
      })), [],
      [],
      []
    ];
    for (const j of records) {
      if (['closed', 'rejected', 'skipped', 'withdrawn', 'hired'].includes(j.stage)) continue;
      groups[j.stage === 'offer' ? 3 : j.stage === 'interview' ? 2 : ['prepared', 'saved'].includes(j.stage) ? 0 : 1].push(j)
    }
    groups.forEach(group => group.sort((a, b) => (b.likelihood ?? -1) - (a.likelihood ?? -1) || (b._ranking_score ?? 0) - (a._ranking_score ?? 0)));
    groups.forEach((group, i) => {
      if (innerWidth < 640 && group.length === 0) return;
      const lane = el('div', 'jh-lane');
      const heading = el('div', 'jh-line');
      heading.append(el('b', '', stages[i]), el('b', '', group.length));
      lane.append(heading);
      const chip = link(stages[i], '#pipeline');
      chip.prepend(el('strong', '', group.length));
      totals.append(chip);
      for (const j of group) {
        const b = button('', () => manage(j), 'jh-card');
        b.append(mark(j), el('span', 'jh-meta', j.company), el('b', '', j.title));
        if (j.likelihood_label) {
          const likelihood = el('span', 'jh-meta', [j.stage, j.applied_at?.slice(0, 10), j.pay, j.likelihood_label].filter(Boolean).join(' · '));
          if (!j.is_read) likelihood.title = 'Estimated likelihood — advert not read yet';
          b.append(likelihood);
        } else {
          b.append(el('span', 'jh-meta', [j.stage, j.applied_at?.slice(0, 10), j.pay].filter(Boolean).join(' · ')));
        }
        if (j.stage === 'prepared') b.append(el('span', 'jh-meta', 'Waiting for you to submit - Legwork marks it applied when the confirmation email arrives'));
        if (j.stage === 'applied' && j.confirmation_at) {
          const evidence = el('span', 'jh-meta', 'Applied · confirmed by email ' + j.confirmation_at.slice(0, 10));
          evidence.title = (j.confirmation_source || 'email') + ' message ' + (j.confirmation_ref || '');
          b.append(evidence)
        }
        b.draggable = !!transitions(j).length;
        b.ondragstart = e => {
          dragging = j;
          e.dataTransfer.setData('text/plain', j.title)
        };
        b.ondragend = () => dragging = null;
        lane.append(b)
      }
      lane.ondragover = e => {
        if (dragging) e.preventDefault()
      };
      lane.ondrop = e => {
        e.preventDefault();
        const target = stages[i].toLowerCase();
        if (!dragging) return;
        if (transitions(dragging).includes(target)) manage(dragging, target);
        else toast('Only forward progress can be recorded. Open the card for options.')
      };
      lanes.append(lane)
    })
  }

  // a role taken off the board (Not for me) disappears from Studio straight away
  new MutationObserver(() => route()).observe(table.tBodies[0] || table, {childList: true});

  function route() {
    const mode = modes.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'today';
    if (innerWidth < 640) compact = true;
    for (const m of modes) $('jh-' + m).hidden = m !== mode;
    document.title = mode[0].toUpperCase() + mode.slice(1) + ' · Legwork';
    classic.hidden = mode === 'today' || (mode === 'discover' && !compact);
    open.hidden = mode !== 'discover';
    apps.hidden = mode !== 'pipeline';
    classic.querySelector('.head').hidden = mode !== 'discover';
    for (const n of classic.querySelectorAll('.head h1, .head .lede')) n.hidden = true;   // Studio's own 'Discover' heading is the only title
    classic.querySelector('.strip').hidden = true;
    $('compact').textContent = compact ? 'Split view' : 'Table view';
    $('compact').hidden = innerWidth < 640;   // phones always get the card list (table rows restyled as cards)
    $('job-reader').parentElement.hidden = compact;
    (compact ? open : $('filter-host')).prepend(filters);
    const toolbar = document.querySelector('.discover-toolbar');
    if (toolbar) toolbar.hidden = compact;   // card/table view carries its own count and filters
    if (mode === 'discover') read();
    if (mode === 'pipeline') board()
  }
  $('compact').onclick = () => {
    compact = !compact;
    route()
  };
  let wasNarrow = innerWidth < 640;
  window.addEventListener('resize', () => {
    const narrow = innerWidth < 640;
    if (narrow === wasNarrow) return;   // re-route only when crossing the phone breakpoint
    wasNarrow = narrow;
    route()
  }, {passive: true});
  filters.addEventListener('click', () => queueMicrotask(read));
  filters.addEventListener('input', () => queueMicrotask(read));
  filters.addEventListener('change', () => queueMicrotask(read));
  new MutationObserver(changes => {
    if (changes.some(c => c.target.tagName === 'TBODY')) {
      today();
      board()
    }
    if (location.hash === '#discover' && changes.some(c => c.target.tagName === 'TBODY' || rows[selected]?.contains(c.target))) read()
  }).observe(table, {
    childList: true,
    subtree: true
  });
  document.addEventListener('keydown', ev => {
    if (!(ev.target instanceof Element) || location.hash !== '#discover' || compact || ev.ctrlKey || ev.metaKey || ev.altKey || ev.target.closest('input,textarea,select,[contenteditable],dialog,.chat,.nfmpop')) return;
    if (ev.key === '/') {
      ev.preventDefault();
      $('q').focus();
      return
    }
    const choices = [...$('match-list').querySelectorAll('.choose')],
      pos = choices.findIndex(b => b.parentElement.classList.contains('chosen'));
    if (pos < 0) return;
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const b = choices[pos + (ev.key === 'ArrowDown' ? 1 : -1)];
      if (b) {
        b.click();
        const chosen = $('match-list').querySelector('.chosen button');
        chosen?.focus({
          preventScroll: true
        });
        chosen?.scrollIntoView({
          block: 'nearest'
        })
      }
    }
    if (ev.key.toLowerCase() === 's' && !ev.repeat) {
      ev.preventDefault();
      $('job-reader').querySelector('button[aria-pressed]')?.click()
    }
  });
  let _rpTimer = null;
  function _fmtEta(s) {
    if (s == null || !isFinite(s) || s <= 0) return '';
    if (s < 60) return `~${Math.round(s)}s left`;
    const m = Math.floor(s / 60), r = Math.round(s % 60);
    return r ? `~${m}m ${r}s left` : `~${m}m left`;
  }
  function _renderReadProgress(st) {
    const box = $('dg-progress'), btn = document.querySelector('[data-read-all]');
    if (!box || !st) return;
    if (!st.running && st.phase === 'idle') { box.hidden = true; return; }
    box.hidden = false;
    const pct = Math.max(0, Math.min(100, Number(st.pct || 0)));
    const total = Number(st.total || 0), done = Number(st.done || 0);
    const eta = _fmtEta(st.eta_s), el = st.elapsed_s ? `${st.elapsed_s}s` : '';
    let title = '';
    if (st.running) {
      if (st.phase === 'fetching') title = total ? `Fetching adverts: ${done} of ${total}` : 'Checking unread adverts…';
      else if (st.phase === 'reading') title = total ? `Reading adverts: ${done} of ${total}` : 'Reading adverts…';
      else if (st.phase === 'saving') title = 'Updating scores and board…';
      else title = 'Reading unread adverts…';
      if (eta) title += ` · ${eta}`;
      else if (el) title += ` · ${el} elapsed`;
      if (btn) { btn.disabled = true; btn.textContent = total ? `Reading ${done}/${total} (${pct}%)` : 'Reading…'; }
    } else if (st.phase === 'error') {
      title = 'Advert reading stopped with an error';
      if (btn) { btn.disabled = false; btn.textContent = 'Retry read unread'; }
    } else {
      const bits = [`${st.read || 0} read`];
      if (st.needs_browser) bits.push(`${st.needs_browser} need a browser`);
      if (st.ai_errors) bits.push(`${st.ai_errors} AI error${st.ai_errors === 1 ? '' : 's'}`);
      if (st.over_cap) bits.push(`${st.over_cap} over daily cap`);
      title = `Finished: ${bits.join(' · ')}`;
      if (btn) { btn.disabled = false; btn.textContent = 'Read all unread'; }
    }
    const subBits = [];
    if (st.running && st.current) subBits.push(st.current);
    if (st.provider) subBits.push(`via ${st.provider}`);
    const stalled = st.running && Number(st.elapsed_s || 0) >= 45 && done === 0;
    const errText = st.last_error ? st.last_error.replace(/\s+/g, ' ').slice(0, 110) : '';
    const acts = [];
    if (st.ai_errors || st.phase === 'error' || stalled) {
      acts.push('<a href="/automations#ai-models">Switch AI model →</a>');
    }
    if (!st.running && (st.needs_browser || st.browser_backlog)) {
      acts.push('<a href="/automations">Open Automations →</a>');
    }
    if (!st.running && st.phase === 'done') {
      acts.push('<button type="button" data-dg-reload>Refresh matches</button>');
    }
    const leftNote = errText
      ? `<span class="dg-prog-err">${esc(errText)}</span>`
      : stalled
        ? '<span class="dg-prog-err">Taking a while — provider may be slow or out of quota.</span>'
        : `<span>${esc(subBits.join(' · ') || (st.note ? st.note.slice(0, 120) : ''))}</span>`;
    box.innerHTML =
      `<div class="dg-prog-top"><b>${esc(title)}</b><span class="dg-prog-pct">${pct}%</span></div>` +
      `<div class="dg-bar"><div class="dg-bar-fill" style="width:${pct}%"></div></div>` +
      `<div class="dg-prog-sub">${leftNote}<span class="dg-prog-act">${acts.join('')}</span></div>`;
  }
  async function _pollReadProgress(once) {
    if (_rpTimer) { clearTimeout(_rpTimer); _rpTimer = null; }
    try {
      const r = await fetch('/read-progress', {cache: 'no-store'});
      if (!r.ok) return;
      const st = await r.json();
      _renderReadProgress(st);
      if (st.running) _rpTimer = setTimeout(() => _pollReadProgress(false), 2000);
    } catch (_) {}
  }
  document.addEventListener('click', ev => {
    if (ev.target instanceof Element && ev.target.closest('[data-dg-reload]')) location.reload();
  });
  document.addEventListener('click', async ev => {   // 'Read all unread' on the morning digest card
    const b = ev.target instanceof Element && ev.target.closest('[data-read-all]');
    if (!b) return;
    ev.preventDefault();
    if (await post({action: 'read_all'}, b)) {
      b.textContent = 'Reading…';
      _renderReadProgress({running: true, phase: 'fetching', total: 0, done: 0, pct: 0, elapsed_s: 0});
      _pollReadProgress(false);
    } else b.disabled = false
  });
  _pollReadProgress(true);
  document.addEventListener('click', ev => {   // the morning digest card opens the role in Discover
    const a = ev.target instanceof Element && ev.target.closest('[data-digest-job]');
    const i = a ? roles.findIndex(j => j.id === a.dataset.digestJob) : -1;
    if (i >= 0 && rows[i] && rows[i].isConnected) {
      ev.preventDefault();
      pick(i)
    }
  });
  document.addEventListener('click', ev => {   // 'N unread' in the Today summary opens Discover on Unread
    const a = ev.target instanceof Element && ev.target.closest('[data-seg]');
    if (a) document.querySelector('[data-rs="' + a.dataset.seg + '"]')?.click()
  });
  addEventListener('hashchange', route);
  if (selected >= 0 && !location.hash) {
    history.replaceState(null, '', '#discover');
    pick(selected)
  }
  today();
  board();
  route();
  $('studio').hidden = false;
})();
