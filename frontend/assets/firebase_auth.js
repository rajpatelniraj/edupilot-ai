import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import {
  GoogleAuthProvider,
  getAuth,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
} from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";

const cfgEl = document.getElementById("fb-auth-config");
if (cfgEl) {
  const statusEl = document.getElementById("fb-status");
  const googleBtn = document.getElementById("fb-google-btn");
  const emailForm = document.getElementById("fb-email-form");
  const resetBtn = document.getElementById("fb-reset-btn");
  const verifyUrl = cfgEl.dataset.verifyUrl || "/auth/firebase/verify/";

  const firebaseApp = initializeApp({
    apiKey: cfgEl.dataset.apiKey,
    authDomain: cfgEl.dataset.authDomain,
    projectId: cfgEl.dataset.projectId,
    appId: cfgEl.dataset.appId,
  });
  const auth = getAuth(firebaseApp);

  function showStatus(msg, isError = true) {
    if (!statusEl) return;
    statusEl.textContent = msg;
    statusEl.className = isError ? "auth-fb-status is-error" : "auth-fb-status is-ok";
    statusEl.hidden = false;
  }

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content && meta.content !== "NOTPROVIDED") {
      return meta.content;
    }
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  async function exchangeToken(user) {
    const idToken = await user.getIdToken(true);
    const res = await fetch(verifyUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify({ id_token: idToken }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      await signOut(auth).catch(() => {});
      showStatus(data.error || "Sign-in failed. Please try again.");
      return;
    }
    window.location.assign(data.redirect || "/");
  }

  function friendlyError(err) {
    const code = (err && err.code) || "";
    if (code === "auth/popup-closed-by-user") return "Sign-in popup was closed.";
    if (code === "auth/popup-blocked") return "Popup blocked by browser. Allow popups and retry.";
    if (code === "auth/invalid-credential" || code === "auth/wrong-password" || code === "auth/user-not-found") {
      return "Invalid email or password.";
    }
    if (code === "auth/too-many-requests") return "Too many attempts. Try again later.";
    if (code === "auth/unauthorized-domain") return "This domain is not authorized in Firebase Console.";
    return "Firebase sign-in failed. Please try again.";
  }

  if (googleBtn) {
    googleBtn.addEventListener("click", async () => {
      googleBtn.disabled = true;
      if (statusEl) statusEl.hidden = true;
      try {
        const provider = new GoogleAuthProvider();
        provider.setCustomParameters({ prompt: "select_account" });
        const cred = await signInWithPopup(auth, provider);
        await exchangeToken(cred.user);
      } catch (err) {
        showStatus(friendlyError(err));
      } finally {
        googleBtn.disabled = false;
      }
    });
  }

  if (emailForm) {
    emailForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = (emailForm.elements.email.value || "").trim();
      const password = emailForm.elements.password.value || "";
      if (!email || !password) {
        showStatus("Enter your email and password.");
        return;
      }
      const btn = emailForm.querySelector('button[type="submit"]');
      if (btn) btn.disabled = true;
      try {
        const cred = await signInWithEmailAndPassword(auth, email, password);
        if (!cred.user.emailVerified) {
          await sendEmailVerification(cred.user).catch(() => {});
          await signOut(auth).catch(() => {});
          showStatus("Please verify your email first. We sent a verification link.", false);
          return;
        }
        await exchangeToken(cred.user);
      } catch (err) {
        showStatus(friendlyError(err));
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }

  if (resetBtn && emailForm) {
    resetBtn.addEventListener("click", async () => {
      const email = (emailForm.elements.email.value || "").trim();
      if (!email) {
        showStatus("Enter your email above to receive a reset link.");
        return;
      }
      resetBtn.disabled = true;
      try {
        await sendPasswordResetEmail(auth, email);
        showStatus("If that email exists in Firebase, a reset link has been sent.", false);
      } catch (err) {
        showStatus(friendlyError(err));
      } finally {
        resetBtn.disabled = false;
      }
    });
  }
}
