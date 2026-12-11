<script lang="ts">
  import { onMount, type Snippet } from "svelte";

  let { title, onclose, children, actions }: {
    title: string; onclose: () => void; children: Snippet; actions: Snippet;
  } = $props();

  let dialog: HTMLDialogElement;
  onMount(() => dialog.showModal());
</script>

<dialog bind:this={dialog} oncancel={(e) => { e.preventDefault(); onclose(); }}>
  <h2>{title}</h2>
  <div class="body">{@render children()}</div>
  <div class="actions">{@render actions()}</div>
</dialog>

<style>
  dialog {
    width: min(460px, calc(100vw - 32px)); padding: 22px; border: 1px solid var(--line); border-radius: 10px;
    background: var(--surface); color: var(--ink); box-shadow: var(--shadow);
  }
  dialog::backdrop { background: var(--overlay); }
  h2 { font-size: 18px; font-weight: 700; }
  .body { margin-top: 12px; }
  .actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 20px; }
</style>
