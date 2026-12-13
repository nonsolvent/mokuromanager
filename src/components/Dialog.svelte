<script lang="ts">
  import { onMount, type Snippet } from "svelte";

  let { title, onclose, children, actions }: {
    title: string; onclose: () => void; children: Snippet; actions: Snippet;
  } = $props();

  let dialog: HTMLDialogElement;
  onMount(() => {
    dialog.showModal();
    // Otherwise the first button gets the focus, and with it a ring nobody asked for. Tab still goes there.
    if (document.activeElement?.tagName !== "INPUT") dialog.focus();
  });
</script>

<dialog tabindex="-1" bind:this={dialog} oncancel={(e) => { e.preventDefault(); onclose(); }}>
  <h2>{title}</h2>
  <div class="body">{@render children()}</div>
  <div class="actions">{@render actions()}</div>
</dialog>

<style>
  dialog {
    width: min(460px, calc(100vw - 32px)); padding: 22px; border: 1px solid var(--line); border-radius: 10px;
    background: var(--surface); color: var(--ink); box-shadow: var(--shadow);
    outline: none;
  }
  dialog::backdrop { background: var(--overlay); }
  h2 { font-size: 18px; font-weight: 700; }
  /* Title and buttons always stay in view; only the middle scrolls when the window is too short for it. */
  dialog[open] { display: flex; flex-direction: column; max-height: calc(100vh - 32px); }
  h2, .actions { flex: none; }
  .body { margin-top: 12px; min-height: 0; overflow-y: auto; }
  .actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 20px; }
</style>
