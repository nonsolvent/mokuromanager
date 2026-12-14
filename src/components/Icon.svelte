<script lang="ts">
  const paths: Record<string, string> = {
    x: "M5 5l10 10M15 5L5 15",
    folder: "M2.5 5.5a1 1 0 0 1 1-1h4l2 2h7a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1h-13a1 1 0 0 1-1-1z",
    file: "M5 2.5h7l3.5 3.5v11a.5.5 0 0 1-.5.5H5a.5.5 0 0 1-.5-.5V3a.5.5 0 0 1 .5-.5zM12 2.5V6h3.5",
    archive: "M3 5.5h14v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM2.5 2.5h15v3h-15zM8 9h4",
    check: "M4 10.5l4 4 8-9",
    alert: "M10 3l8 14H2zM10 8v4M10 14.6v.4",
    book: "M10 5.5C8 4 5.5 3.7 3 4v11.5c2.5-.3 5 0 7 1.5 2-1.5 4.5-1.8 7-1.5V4c-2.5-.3-5 0-7 1.5zM10 5.5V17",
    text: "M5 4.5h10M10 4.5v11M7.5 15.5h5",
    brush: "M16.5 3.5c-1 0-6.5 5.2-8.3 7.4l1.9 1.9c2.2-1.8 7.4-7.3 7.4-8.3a1 1 0 0 0-1-1zM8 12.8c-1.8 0-3 1.2-3 3 0 .9-.6 1.5-1.5 1.7 3 .8 6.3.2 6.3-2.9z",
    hash: "M8 3.5l-1.5 13M13.5 3.5l-1.5 13M4.5 7.5h12M3.5 12.5h12",
    pencil: "M13 3.5l3.5 3.5-9 9H4v-3.5zM11 5.5l3.5 3.5",
    zip: "M10 3v9M6.5 8.5L10 12l3.5-3.5M3.5 16.5h13",
    external: "M8.5 4.5h-5v12h12v-5M11.5 3.5h5v5M16.5 3.5l-8 8",
    info: "M10 2.8a7.2 7.2 0 1 0 0 14.4 7.2 7.2 0 0 0 0-14.4zM10 9v5M10 6.2v.4",
    stop: "M6 6h8v8H6z",
    plus: "M10 4v12M4 10h12",
    trash: "M3.5 5.5h13M8 5.5V3.5h4v2M5 5.5l.8 11a1 1 0 0 0 1 1h6.4a1 1 0 0 0 1-1l.8-11M8.5 8.5v6M11.5 8.5v6",
    chevron: "M5 8l5 5 5-5",
    sun: "M10 6.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM10 2.5v1.6M10 15.9v1.6M2.5 10h1.6M15.9 10h1.6M4.7 4.7l1.1 1.1M14.2 14.2l1.1 1.1M4.7 15.3l1.1-1.1M14.2 5.8l1.1-1.1",
    moon: "M16.5 12.2A7 7 0 0 1 7.8 3.5a7 7 0 1 0 8.7 8.7z",
  };
  let { name, size = 18 }: { name: string; size?: number } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d={paths[name]} />
</svg>
