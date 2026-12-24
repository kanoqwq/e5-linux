'use strict';
'require view';
'require poll';
'require rpc';
'require mu300.common as M';

/* 短信 -- 聊天式界面。数据在设备本地池（mu300-smsd 与 SIM 同步）：
 *   左列会话列表（按联系人分组，最新时间排序，未读徽标）
 *   右侧对话区：气泡（收到的左侧灰底 / 发出的右侧品牌底）+ 时间戳
 *   底部输入栏：号码 + 内容，Enter 发送、Shift+Enter 换行
 * 打开会话时逐条取全文（sms_show 顺带把未读标记已读）。列表/取文都是纯文件读，
 * 发送与 SIM 同步走 AT（后者后台执行）。删除单条：气泡上右键或长按。 */

var MAX_PAGES = 5;   /* 一次聚合的池子页数（每页 10 条），纯文件读，很便宜 */

function conversationList(page) {
	return rpc.declare({ object: 'mu300dash', method: 'sms_list', params: [ 'page' ], expect: { '': {} }, nobatch: true })(page);
}
function conversationDelete(id, sim) {
	return rpc.declare({ object: 'mu300dash', method: 'sms_delete', params: [ 'id', 'sim' ], expect: { '': {} }, nobatch: true })(id, sim);
}

return view.extend({
	handleSaveApply: null,
	handleSave: null,
	handleReset: null,
	load: function() { return Promise.resolve(); },

	render: function() {
		M.injectCss();
		M.watchSms();
		var root = document.createElement('div');
		root.className = 'mud mud-sms';
		root.innerHTML = `
<div class="mud-sms-heading">
  <h2>短信</h2><span id="mud-sms-stat" class="mud-note" aria-live="polite"></span>
</div>
<div class="mud-note" id="mud-sms-capacity" style="display:none"></div>
<div class="mud-sms-toolbar">
  <label class="mud-sms-filter" for="mud-sms-filter"><span>查看</span>
    <select id="mud-sms-filter"><option value="">全部 SIM</option><option value="0">SIM1</option><option value="1">SIM2</option></select>
  </label>
  <div class="mud-sms-actions">
    <button type="button" class="mud-btn" id="mud-sms-refresh">刷新</button>
    <button type="button" class="mud-btn" id="mud-sms-sync">从 SIM 同步</button>
  </div>
  <button type="button" class="mud-btn warn" id="mud-sms-clear">清空本地池</button>
  <button type="button" class="mud-btn warn" id="mud-sms-delete-conversation" disabled>删除会话</button>
</div>
<div class="mud-chat">
  <aside class="mud-sms-sidebar">
    <div class="mud-sms-pane-title">会话</div>
    <div class="mud-convs" id="mud-sms-convs"><div class="mud-note">加载中…</div></div>
  </aside>
  <section class="mud-thread">
    <div class="mud-sms-pane-title" id="mud-sms-peer">新短信</div>
    <div class="mud-msgs" id="mud-sms-msgs" aria-live="polite"></div>
    <div class="mud-sms-compose">
      <div class="mud-sms-address">
        <label for="mud-sms-num"><span>收件人</span>
          <input id="mud-sms-num" type="tel" autocomplete="tel" placeholder="号码，如 10086 或 +86…" spellcheck="false"/>
        </label>
        <label for="mud-sms-card"><span>发送卡</span>
          <select id="mud-sms-card"><option value="">当前数据卡</option><option value="0">SIM1</option><option value="1">SIM2</option></select>
        </label>
      </div>
      <div class="mud-comp">
        <textarea id="mud-sms-text" aria-label="短信内容" placeholder="短信内容（Enter 发送，Shift+Enter 换行）" rows="3"></textarea>
        <button type="button" class="mud-btn on" id="mud-sms-send">发送</button>
      </div>
    </div>
  </section>
</div>
<div class="mud-note" id="mud-sms-note">选择发送卡不会切换移动数据卡。删除单条：点击气泡上的删除按钮。</div>`;
		root.prepend(E('link', { rel: 'stylesheet', href: L.resource('view/mu300/sms.css') }));
		M.localize(root);
		this.Q = function(id) { return root.querySelector('#mud-' + id); };
		this.sel = null;          /* 当前会话的 peer */
		this.convs = {};          /* peer -> {msgs:[], unread:n} */
		this.emptyThread();
		this.wire(root);
		this.reload();
		return root;
	},

	emptyThread: function() {
		this.conversationButton();
		this.Q('sms-peer').textContent = M.translate('新短信');
		this.Q('sms-msgs').innerHTML = '<div class="mud-sms-empty">' +
			'<svg viewBox="0 0 24 24" width="32" height="32" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4 7 8 6 8-6"/></svg>' +
			'<strong>' + M.esc(M.translate('暂无短信')) + '</strong>' +
			'<span>' + M.esc(M.translate('选择会话查看短信，或填写收件人开始新短信。')) + '</span></div>';
	},

	wire: function(root) {
		var self = this;

		this.Q('sms-delete-conversation').onclick = function() { return self.delConversation(); };
		this.Q('sms-refresh').onclick = function() { self.reload(); };
		this.Q('sms-filter').onchange = function() { self._sig = null; self.sel = null; self.reload(); };
		/* 每 5 s 自动刷新（纯本地池读）；打开中的会话随 build() 重渲染，滚动位置保持 */
		poll.add(function() { return self.reload(); }, 5);
		this.Q('sms-sync').onclick = function() {
			var btn = this;
			M.busy(btn, true);
			M.toast('正在后台从 SIM 同步（AT+CMGL）…', { type: 'busy' });
			L.resolveDefault(M.callSmsSync()).then(function() {
				M.busy(btn, false);
				M.toast('SIM 同步已开始，几秒后自动刷新。', { type: 'success' });
				setTimeout(function() { self.reload(); }, 8000);
			});
		};
		this.Q('sms-clear').onclick = function() {
			if (self._conversationDeleting) return;
			M.confirmBox('清空本地短信池', '只删本地文件，SIM 上的不动。', { danger: true, okText: '清空' })
				.then(function(go) {
					if (!go) return;
					L.resolveDefault(M.callSmsDel('all')).then(function(r) {
						if (!r || !r.ok) {
							self.note(M.translate('删除失败') + (r && r.error ? ': ' + r.error : ''), 'error');
							return;
						}
						self.sel = null;
						self.reload();
					});
				});
		};
		this.Q('sms-send').onclick = function() { self.send(); };
		var txt = this.Q('sms-text');
		txt.addEventListener('keydown', function(ev) {
			if (ev.isComposing || ev.keyCode === 229) return;
			if (ev.key == 'Enter' && !ev.shiftKey) { ev.preventDefault(); self.send(); }
		});
		txt.addEventListener('input', function() {
			this.style.height = 'auto';
			this.style.height = Math.min(120, this.scrollHeight) + 'px';
		});
	},

	/* Capture all pages before confirmation; delete only those exact IDs, serially. */
	conversationScope: function() {
		return String(this.Q('sms-filter').value);
	},

	conversationCurrent: function(scope) {
		return this.Q('sms-delete-conversation').isConnected && this.conversationScope() === scope;
	},

	conversationButton: function() {
		var btn = this.Q('sms-delete-conversation');
		btn.disabled = !!this._conversationDeleting || !this.sel || !this.convs[this.sel];
	},

	conversationSnapshot: function(peer, scope) {
		var self = this, page = 1, seen = Object.create(null), ids = [];
		function step() {
			if (!self.conversationCurrent(scope)) return Promise.reject(new Error(M.translate('查看卡槽已改变，请重新确认操作')));
			return conversationList(String(page)).then(function(r) {
				if (!self.conversationCurrent(scope)) throw new Error(M.translate('查看卡槽已改变，请重新确认操作'));
				if (!r || r.error || r.ok === false || r.ok === 0 || !Array.isArray(r.msgs))
					throw new Error(r && r.error || M.translate('短信列表读取失败'));
				var pages = r.pages == null ? 1 : Number(r.pages);
				if (!Number.isSafeInteger(pages) || pages < 1) throw new Error(M.translate('短信列表读取失败'));
				r.msgs.forEach(function(m) {
					if ((m.peer || '?') !== peer || !(scope === '' || String(m.card) === scope)) return;
					var id = String(m.id);
					if (!/^\d+$/.test(id)) throw new Error(M.translate('短信编号无效'));
					if (!seen[id]) { seen[id] = true; ids.push(id); }
				});
				if (page < pages) { page++; return step(); }
				return ids;
			});
		}
		return step();
	},

	delConversation: function() {
		var self = this, peer = this.sel, scope = this.conversationScope();
		if (this._conversationDeleting || !peer || !this.convs[peer]) return Promise.resolve();
		this._conversationDeleting = true;
		this.conversationButton();
		var done = 0, total = 0, started = false;
		return Promise.resolve().then(function() { return self.conversationSnapshot(peer, scope); }).then(function(ids) {
			total = ids.length;
			if (!total) { self.note('会话已无可删除的短信。', 'info'); return; }
			return M.choiceBox('删除整个会话',
				M.translate('会话') + '：' + peer + '\n' + (scope === '' ? M.translate('全部 SIM') : 'SIM' + (Number(scope) + 1)) + '\n' +
				M.translate('将删除') + ' ' + total + ' ' + M.translate('条短信，删除后不可恢复。'),
				[ { label: '取消', value: null },
				  { label: '仅删本地', value: 'local' },
				  { label: '本地 + SIM', value: 'sim', danger: true } ]).then(function(choice) {
				if (!choice) return;
				self.note('正在删除会话…', 'busy');
				function step() {
					if (!self.conversationCurrent(scope)) throw new Error(M.translate('查看卡槽已改变，请重新确认操作'));
					started = true;
					return conversationDelete(ids[done], choice === 'sim' ? '1' : '0').then(function(r) {
						if (!r || !(r.ok === true || r.ok === 1))
							throw new Error(r && r.error || M.translate('删除失败'));
						if (self.cache) delete self.cache[ids[done]];
						done++;
						if (done < total) return step();
						self.note(M.translate('会话删除完成') + ' · ' + done + ' ' + M.translate('条') +
							'（' + M.translate(choice === 'sim' ? '本地 + SIM' : '仅删本地') + '）', 'success');
					});
				}
				return step();
			});
		}).catch(function(error) {
			self.note(M.translate('会话删除未完成') + ' · ' + done + '/' + total + '：' + error.message, 'error');
		}).then(function() {
			self._conversationDeleting = false;
			self.conversationButton();
			if (started && self.Q('sms-delete-conversation').isConnected) {
				self._sig = null;
				return self.reload();
			}
		});
	},

	/* 删除走气泡右上角的垃圾桶图标，多选对话框区分「仅本地 / 本地+SIM」 */
	delMsg: function(id) {
			if (this._conversationDeleting) return;
			var self = this;
			M.choiceBox('删除这条短信', '删除后不可恢复。',
				[ { label: '取消', value: null },
				  { label: '仅删本地', value: 'local' },
				  { label: '本地 + SIM', value: 'sim', danger: true } ])
				.then(function(choice) {
					if (!choice) return;
					L.resolveDefault(M.callSmsDel(id, choice === 'sim')).then(function(r) {
						r = r || {};
						if (!r.ok) { self.note(M.translate('删除失败') + (r.error ? ': ' + r.error : ''), 'error'); return; }
						delete self.cache[id];
						self.note(choice === 'sim' ? '已删除（本地 + SIM）' : '已删除（仅本地）', 'success');
						self.reload();
					});
				});
		},

	/* 动态提示统一走顶部 toast；页面底部那行只保留静态帮助文案 */
	note: function(t, type) { M.toast(t, { type: type || 'info' }); },

	send: function() {
		var self = this;
		if (this._sending) return;
		var num = (this.Q('sms-num').value || '').trim();
		var draft = this.Q('sms-text').value || '';
		var text = draft.replace(/\s+$/, '');
		if (!num || !text) { this.note('号码和内容都要填。', 'error'); return; }
		var btn = this.Q('sms-send');
		this._sending = true;
		M.busy(btn, true);
		this.note('发送中…', 'busy');
		L.resolveDefault(M.callSmsSend(num, text, this.Q('sms-card').value)).then(function(r) {
			r = r || {};
			M.busy(btn, false);
			self._sending = false;
			if (r.ok) {
				self.note('已发送，稍后自动刷新。', 'success');
				if (self.Q('sms-text').value === draft) self.Q('sms-text').value = '';
				setTimeout(function() { self.reload(); }, 2500);
			} else {
				self.note('发送失败：' + (r.error || '未知错误') + (r.busy ? '（AT 通道正忙，稍后重试）' : ''), 'error');
			}
		}, function() { self._sending = false; M.busy(btn, false); self.note('调用失败', 'error'); });
	},

	/* 聚合池子里的几页，按联系人分组 */
	reload: function() {
		var self = this;
		var seq = this._reloadSeq = (this._reloadSeq || 0) + 1;
		var all = [], page = 1;
		var step = function() {
			return L.resolveDefault(M.callSmsList(page)).then(function(r) {
				if (seq !== self._reloadSeq) return;
				if (!r || r.error || r.ok === 0 || !Array.isArray(r.msgs)) {
					var error = r && r.error || M.translate('短信列表读取失败');
					if (self._listError !== error) self.note(error, 'error');
					self._listError = error;
					if (!self._sig) self.Q('sms-convs').innerHTML = '<div class="mud-note">' + M.esc(error) + '</div>';
					return;
				}
				all = all.concat(r.msgs || []);
				var pages = r.pages || 1;
				if (page < pages && page < MAX_PAGES) { page++; return step(); }
				self._listError = null;
				self.stat = r;
				self.build(all);
			});
		};
		return step();
	},

	build: function(all) {
		var self = this;
		var filter = this.Q('sms-filter').value;
		if (filter !== '') all = all.filter(function(m) { return String(m.card) === filter; });
		/* 分片补齐可能只更新原 ID 的内容；签名须包含摘要及正文版本。
		 * 数据完全不变时保留 DOM，避免轮询重绘闪烁。 */
		var sig = JSON.stringify([this.stat && this.stat.total,
			this.stat && this.stat.sim_used, this.stat && this.stat.sim_total, all]);
		if (sig === this._sig) return;
		this._sig = sig;
		this.versions = {};
		all.forEach(function(m) {
			self.versions[m.id] = JSON.stringify([m.revision, m.preview]);
		});
		Object.keys(this.cache || {}).forEach(function(id) {
			if (!(id in self.versions)) delete self.cache[id];
		});
		this.convs = {};
		all.forEach(function(m) {
			var peer = m.peer || '?';
			if (!self.convs[peer]) self.convs[peer] = { msgs: [], unread: 0 };
			self.convs[peer].msgs.push(m);
			if (m.status === 'unread') self.convs[peer].unread++;
		});
		var peers = Object.keys(this.convs).sort(function(a, b) {
			var ma = self.convs[a].msgs[0], mb = self.convs[b].msgs[0];
			return (mb && mb.time || '').localeCompare(ma && ma.time || '');
		});
		var st = this.stat || {};
		this.Q('sms-stat').textContent = M.translate('· ' + (st.total || all.length) + ' 条' +
			(st.unread ? '，' + st.unread + ' 条未读' : '') + ' · ' + peers.length + ' 个会话');
		var cap = this.Q('sms-capacity');
		var fresh = st.sim_seen && (Date.now() / 1000 - st.sim_seen < 120);
		cap.style.display = fresh && st.sim_total > 0 ? '' : 'none';
		if (fresh && st.sim_total > 0) {
			cap.textContent = M.translate('SIM 存储') + ': ' + st.sim_used + '/' + st.sim_total +
				(st.sim_used >= st.sim_total ? ' · ' + M.translate('SIM 存储已满；自动归档尚未释放空间，请检查短信服务。') : '');
			cap.style.color = st.sim_used >= st.sim_total ? 'var(--error,#c93636)' : '';
		}
		var box = this.Q('sms-convs');
		if (!peers.length) {
			this.sel = null;
			this.emptyThread();
			box.innerHTML = '<div class="mud-sms-list-empty"><strong>' + M.esc(M.translate('暂无会话')) + '</strong><span>' + M.esc(M.translate('收到的短信会显示在这里，可尝试从 SIM 同步。')) + '</span></div>';
			return;
		}
		box.innerHTML = peers.map(function(p) {
			var cv = self.convs[p];
			var last = cv.msgs[0];
			return '<div class="mud-conv' + (p === self.sel ? ' sel' : '') + '" data-peer="' + M.esc(p) + '">' +
				'<div class="n"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + M.esc(p) + '</span>' +
				(cv.unread ? '<span class="mud-badge">' + cv.unread + '</span>' : '') + '</div>' +
				'<div class="p">' + M.esc((last.dir === 'mo' ? M.translate('我: ') : '') + (last.preview || '')) + '</div>' +
				'<div class="p" style="opacity:.7">' + M.esc(last.time || '') + '</div></div>';
		}).join('');
		box.querySelectorAll('.mud-conv').forEach(function(el) {
			el.onclick = function() { self.open(el.getAttribute('data-peer')); };
		});
		if (this.sel && this.convs[this.sel]) this.open(this.sel);
		else { this.sel = null; this.emptyThread(); }
	},

	/* 全文按 ID 和内容版本缓存，分片补齐后重新读取。 */
	open: function(peer) {
		var self = this;
		var keepScroll = this.Q('sms-msgs') ? this.Q('sms-msgs').scrollTop : 0;
		this.sel = peer;
		this.conversationButton();
		this.Q('sms-peer').textContent = peer;
		this.cache = this.cache || {};
		this.Q('sms-num').value = peer.replace(/[^+0-9]/g, '');
		this.Q('sms-convs').querySelectorAll('.mud-conv').forEach(function(el) {
			el.className = (el.getAttribute('data-peer') === peer ? 'mud-conv sel' : 'mud-conv');
		});
		var cv = this.convs[peer];
		var msgsEl = this.Q('sms-msgs');
		msgsEl.innerHTML = '';
		cv.msgs.slice().reverse().forEach(function(m) {   /* 旧 -> 新 */
			var div = document.createElement('div');
			div.className = 'mud-bub' + (m.dir === 'mo' ? ' out' : '');
			div.setAttribute('data-id', m.id);
			var version = self.versions[m.id];
			var cached = self.cache[m.id];
			var full = cached && cached.version === version ? cached.body : '';
			div.innerHTML = '<span class="bd">' + M.esc(full || m.preview || '') +
				(!full && m.preview && m.preview.length >= 44 ? '…' : '') + '</span>' +
				'<span class="tm">' + M.esc((m.sim || '来源未知') + ' · ' + ((m.time || '').split(' ').pop() || '')) + '</span>';
			msgsEl.appendChild(div);
			if (!full && m.status === 'unread') div.querySelector('.bd').style.fontWeight = '600';
			msgsEl.scrollTop = keepScroll;
			/* 没缓存的才拉全文（本地池读）：拉到后缓存，重绘直接用 */
			if (!full) {
				L.resolveDefault(M.callSmsShow(m.id)).then(function(r) {
					r = r || {};
					if (!r.ok || self.versions[m.id] !== version) return;
					/* show 的输出是头部 + "---" + 正文（单换行，无空行）：
					 * 按 \n\n 切分会取到空串——气泡被清空的根源 */
					var body = (r.text || '').split('\n---\n').slice(1).join('\n---\n').trim();
					if (!body) return;
					self.cache[m.id] = { version: version, body: body };
					var bd = div.querySelector('.bd');
					if (bd && document.contains(div)) {
						bd.textContent = body;
						bd.style.fontWeight = '';
						bd.classList.add('fadein');   /* 预览 -> 全文的淡入过渡 */
					}
				});
			}
			/* 垃圾桶删除按钮：气泡右上角，悬停显形（触屏常显由 opacity 常开保证） */
			var del = document.createElement('button');
			del.className = 'mud-del';
			del.title = M.translate('删除');
			del.innerHTML = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
				'<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/>' +
				'<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/></svg>';
			del.onclick = function(ev) { ev.stopPropagation(); self.delMsg(m.id); };
			div.appendChild(del);
		});
		msgsEl.scrollTop = msgsEl.scrollHeight;
	}
});
