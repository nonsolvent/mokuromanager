<script lang="ts">
  import { call } from "../lib/backend";
  import { app } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { onclose }: { onclose: () => void } = $props();

  let step = $state<"intro" | "code">("intro");
  let code = $state("");
  let busy = $state(false);
  let error = $state<string | null>(null);
  let closed = false;

  // Connected here also means the notice below was accepted.
  const managing = $derived(!!app.colab.email && app.target === "colab");

  async function attempt(action: () => Promise<void>) {
    busy = true;
    error = null;
    try {
      await action();
    } catch (e) {
      error = (e as Error).message;
      step = "intro";
      code = "";
    } finally {
      busy = false;
    }
  }

  const connect = () =>
    attempt(async () => {
      const result = await call("colab.connect");
      if (closed) return;
      if (result.needsCode) step = "code";
      else app.colabConnected(result.email);
    });

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    attempt(async () => {
      const result = await call("colab.submitCode", { code });
      if (!closed) app.colabConnected(result.email);
    });
  };

  function close() {
    closed = true;
    if (!managing) call("colab.cancelConnect").catch(() => {});
    onclose();
  }
</script>

<Dialog title={managing ? "Google Colab" : "Process on Google Colab"} onclose={close}>
  {#if managing}
    <p>Connected as <strong>{app.colab.email}</strong>.</p>
    <p class="muted">Disconnecting removes the sign-in from this computer. To withdraw the permission itself, use your Google account's security settings.</p>
  {:else if step === "intro"}
    <p>OCR runs on a free Google GPU instead of this computer.</p>
    <ul class="muted">
      <li>The volume's pages are uploaded to a temporary Google machine, which is shut down when you close the app.</li>
      <li>Google asks you to approve access for “Google Auth Library”, not mokuro manager. That is the sign-in Google's own Colab tool uses. It covers Colab, Google Cloud and Drive files it creates. This app only uses Colab.</li>
      <li>Free GPUs aren't guaranteed, and Google can end a session at any time. Finished pages are kept.</li>
    </ul>
    <p class="muted">Never used Colab with this account? <button class="inline" onclick={() => app.openColabSite()}>Open Colab</button> once and accept its terms first.</p>
  {:else}
    <form id="colab-code" onsubmit={submit}>
      <label for="code">Sign in on the page that opened in your browser, then paste the code it shows you.</label>
      <!-- svelte-ignore a11y_autofocus -->
      <input id="code" bind:value={code} autocomplete="off" spellcheck="false" autofocus />
    </form>
  {/if}
  {#if error}<p class="error" role="alert">{error}.</p>{/if}
  {#if !app.colab.installed}<p class="error">The Colab tool isn't installed. See AGENTS.md.</p>{/if}

  {#snippet actions()}
    <button class="btn" onclick={close}>{managing ? "Close" : "Cancel"}</button>
    {#if managing}
      <button class="btn danger" onclick={() => app.disconnectColab()}>Disconnect</button>
    {:else if step === "intro"}
      <button class="btn primary" disabled={busy || !app.colab.installed} onclick={connect}>{busy ? "Connecting…" : "Connect Google account"}</button>
    {:else}
      <button class="btn primary" type="submit" form="colab-code" disabled={busy || !code.trim()}>{busy ? "Checking…" : "Connect"}</button>
    {/if}
  {/snippet}
</Dialog>

<style>
  p + p { margin-top: 8px; }
  ul { margin: 10px 0 0; padding-left: 20px; display: grid; gap: 6px; }
  .inline { padding: 0; color: var(--accent); font-weight: 700; text-decoration: underline; text-underline-offset: 3px; }
  ul + p { margin-top: 12px; }
  label { display: block; margin-bottom: 10px; }
  input {
    width: 100%; min-height: 36px; padding: 0 10px; font: inherit; color: inherit; user-select: text; -webkit-user-select: text;
    border: 1px solid var(--line); border-radius: var(--radius); background: var(--paper);
  }
  .error { margin-top: 12px; color: var(--danger); overflow-wrap: anywhere; }
</style>
