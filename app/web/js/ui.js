/* Sunbeam web client — modal and toast chrome.
 * Loaded as a classic script; registers its slice on window.Sunbeam.parts. */
(function (global) {
  'use strict';
  const ns = global.Sunbeam || (global.Sunbeam = {});
  ns.parts = ns.parts || {};
  Object.assign(ns.parts, {
    confirmAction(title, message, commandName, payload) {
      this.pendingCommand = { name: commandName, payload };
      document.getElementById('modal-title').textContent = title;
      document.getElementById('modal-message').textContent = message;

      if (commandName === 'disconnect') {
        document.getElementById('modal-confirm').textContent = 'Disconnect';
      } else if (commandName === 'revoke') {
        document.getElementById('modal-confirm').textContent = 'Revoke';
      } else {
        document.getElementById('modal-confirm').textContent = 'Confirm';
      }

      this.showModal();
    },

    confirmModal() {
      // Read the command before closing the modal: hiding it clears the pending slot, so
      // clearing first made every confirmed action a no-op.
      const command = this.pendingCommand;
      this.hideModal(true);
      this.pendingCommand = null;
      if (!command) return;

      const { name, payload } = command;
      if (name === 'disconnect') {
        this.token = null;
        localStorage.removeItem('ib_session');
        if (this.ws) this.ws.close();
        window.location.reload();
      } else if (name === 'revoke') {
        fetch('/api/revoke', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${this.token}`
          },
          body: JSON.stringify(payload)
        }).then(res => {
          if (res.ok) {
            this.showToast('Client revoked', 'success');
            this.loadPairingPage();
          }
        });
      } else {
        const pending = this.postCommand(name, payload);
        if (name === 'network.hotspot_mode') this.setHotspotBusy(true);
        Promise.resolve(pending).finally(() => {
          if (name === 'network.hotspot_mode') this.setHotspotBusy(false);
        });
      }

      this.pendingCommand = null;
    },

    showModal() {
      document.getElementById('modal-overlay').classList.remove('hidden');
      document.getElementById('modal').classList.remove('hidden');
      document.getElementById('modal-confirm').focus();
    },

    hideModal(keepPending = false) {
      document.getElementById('modal-overlay').classList.add('hidden');
      document.getElementById('modal').classList.add('hidden');
      if (!keepPending) this.pendingCommand = null;
    },

    /* ---- bottom sheets ------------------------------------------------- */

    openSheet(sheet, scrim) {
      if (!sheet) return;
      sheet.style.transform = '';
      sheet.style.transition = '';
      sheet.hidden = false;
      sheet.classList.add('open');
      if (scrim) scrim.hidden = false;
    },

    closeSheet(sheet, scrim) {
      if (sheet) {
        sheet.hidden = true;
        sheet.classList.remove('open');
        sheet.style.transform = '';
        sheet.style.transition = '';
      }
      if (scrim) scrim.hidden = true;
    },

    /** Drag the grabber or header down to dismiss. Pointer events cover touch and mouse. */
    attachSheetGestures(sheet, close) {
      if (!sheet || sheet.dataset.gestures) return;
      sheet.dataset.gestures = '1';
      const handles = sheet.querySelectorAll('.sheet-grabber, .dash-drawer-head');
      let startY = null;
      let dy = 0;
      handles.forEach(handle => {
        handle.style.touchAction = 'none';
        handle.addEventListener('pointerdown', event => {
          if (event.target.closest('button')) return;
          startY = event.clientY;
          dy = 0;
          sheet.style.transition = 'none';
          if (handle.setPointerCapture) {
            try { handle.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
          }
        });
        handle.addEventListener('pointermove', event => {
          if (startY === null) return;
          dy = Math.max(0, event.clientY - startY);
          sheet.style.transform = `translateY(${dy}px)`;
        });
        const end = () => {
          if (startY === null) return;
          const far = dy > Math.min(120, sheet.offsetHeight / 3);
          startY = null;
          sheet.style.transition = '';
          if (far) close();
          else sheet.style.transform = '';
        };
        handle.addEventListener('pointerup', end);
        handle.addEventListener('pointercancel', end);
      });
    },

    showToast(message, type = 'info') {
      const container = document.getElementById('toast-container');
      const toast = document.createElement('div');
      toast.className = `toast ${type}`;
      toast.setAttribute('role', 'status');
      toast.textContent = message;
      container.appendChild(toast);

      setTimeout(() => {
        toast.remove();
      }, 4000);
    }
  });
})(window);
