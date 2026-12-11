<script lang="ts">
import I18nKey from "@i18n/i18nKey";
import { i18n } from "@i18n/translation";
import Icon from "@iconify/svelte";
import { getDefaultHue, getHue, setHue } from "@utils/setting-utils";
import { onMount } from "svelte";

let hue = getHue();
const defaultHue = getDefaultHue();
let fontSize = currentFontSize();

function currentFontSize(): number {
	// 未手动设置时跟随正文的手机、桌面默认值。
	return Number.parseInt(document.documentElement.style.getPropertyValue("--reading-font-size"), 10)
		|| (window.matchMedia("(min-width: 768px)").matches ? 18 : 17);
}

function setFontSize(value: number | null): void {
	// 限定保存范围；存储不可用时仍可在当前页面调整。
	if (value !== null && (!Number.isInteger(value) || value < 14 || value > 24)) return;
	const root = document.documentElement;
	if (value === null) root.style.removeProperty("--reading-font-size");
	else root.style.setProperty("--reading-font-size", `${value}px`);
	fontSize = currentFontSize();
	try {
		if (value === null) localStorage.removeItem("reading-font-size");
		else localStorage.setItem("reading-font-size", String(value));
	} catch { /* 本次调整已生效，无需阻断阅读。 */ }
}

onMount(() => {
	const media = window.matchMedia("(min-width: 768px)");
	const updateDefault = () => { fontSize = currentFontSize(); };
	media.addEventListener("change", updateDefault);
	return () => media.removeEventListener("change", updateDefault);
});

function resetHue() {
	hue = getDefaultHue();
}

$: if (hue || hue === 0) {
	setHue(hue);
}
</script>

<div id="display-setting" class="float-panel float-panel-closed absolute transition-all w-80 right-4 px-4 py-4">
    <div class="mb-5 pb-4 border-b border-black/10 dark:border-white/10">
        <div class="flex items-center justify-between gap-2 mb-3">
            <label for="reading-font-size" class="font-bold text-lg text-neutral-900 dark:text-neutral-100">正文字号</label>
            <output for="reading-font-size" aria-live="polite" class="font-bold text-[var(--primary)]">{fontSize}px</output>
            <button type="button" aria-label="恢复默认字号" on:click={() => setFontSize(null)}
                    class="btn-regular rounded-md px-2 py-1 text-sm">恢复默认</button>
        </div>
        <input id="reading-font-size" type="range" min="14" max="24" step="1" value={fontSize}
               on:input={(event) => setFontSize(Number(event.currentTarget.value))}
               class="w-full h-6 cursor-pointer accent-[var(--primary)]">
        <div class="flex justify-between text-sm text-neutral-500"><span>小</span><span>大</span></div>
    </div>
    <div class="flex flex-row gap-2 mb-3 items-center justify-between">
        <div class="flex gap-2 font-bold text-lg text-neutral-900 dark:text-neutral-100 transition relative ml-3
            before:w-1 before:h-4 before:rounded-md before:bg-[var(--primary)]
            before:absolute before:-left-3 before:top-[0.33rem]"
        >
            {i18n(I18nKey.themeColor)}
            <button aria-label="Reset to Default" class="btn-regular w-7 h-7 rounded-md  active:scale-90 will-change-transform"
                    class:opacity-0={hue === defaultHue} class:pointer-events-none={hue === defaultHue} on:click={resetHue}>
                <div class="text-[var(--btn-content)]">
                    <Icon icon="fa6-solid:arrow-rotate-left" class="text-[0.875rem]"></Icon>
                </div>
            </button>
        </div>
        <div class="flex gap-1">
            <div id="hueValue" class="transition bg-[var(--btn-regular-bg)] w-10 h-7 rounded-md flex justify-center
            font-bold text-sm items-center text-[var(--btn-content)]">
                {hue}
            </div>
        </div>
    </div>
    <div class="w-full h-6 px-1 bg-[oklch(0.80_0.10_0)] dark:bg-[oklch(0.70_0.10_0)] rounded select-none">
        <input aria-label={i18n(I18nKey.themeColor)} type="range" min="0" max="360" bind:value={hue}
               class="slider" id="colorSlider" step="5" style="width: 100%">
    </div>
</div>


<style lang="stylus">
    #display-setting
      #colorSlider
        -webkit-appearance none
        height 1.5rem
        background-image var(--color-selection-bar)
        transition background-image 0.15s ease-in-out

        /* Input Thumb */
        &::-webkit-slider-thumb
          -webkit-appearance none
          height 1rem
          width 0.5rem
          border-radius 0.125rem
          background rgba(255, 255, 255, 0.7)
          box-shadow none
          &:hover
            background rgba(255, 255, 255, 0.8)
          &:active
            background rgba(255, 255, 255, 0.6)

        &::-moz-range-thumb
          -webkit-appearance none
          height 1rem
          width 0.5rem
          border-radius 0.125rem
          border-width 0
          background rgba(255, 255, 255, 0.7)
          box-shadow none
          &:hover
            background rgba(255, 255, 255, 0.8)
          &:active
            background rgba(255, 255, 255, 0.6)

        &::-ms-thumb
          -webkit-appearance none
          height 1rem
          width 0.5rem
          border-radius 0.125rem
          background rgba(255, 255, 255, 0.7)
          box-shadow none
          &:hover
            background rgba(255, 255, 255, 0.8)
          &:active
            background rgba(255, 255, 255, 0.6)

</style>
