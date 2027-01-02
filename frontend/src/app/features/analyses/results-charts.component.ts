import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import type { EChartsType } from 'echarts/core';

import type { AnalysisStatistics, DataMode } from '../../api/generated/types.gen';
import { dataModeLabel } from '../../shared/format';
import { bandCountsOption, temperatureOption } from './results-charts';

@Component({
  selector: 'app-results-charts',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="charts">
      <div #bandChart class="chart" role="img" [attr.aria-label]="bandChartLabel()"></div>
      <div
        #temperatureChart
        class="chart"
        role="img"
        [attr.aria-label]="temperatureChartLabel()"
      ></div>
    </div>
    @if (chartError(); as message) {
      <p class="alert alert-warning" role="alert">{{ message }}</p>
    }
  `,
  styles: `
    :host {
      --hs-muted: var(--muted, #b8b8b8);
      --hs-body: var(--font-body, Inter, system-ui, sans-serif);
      display: block;
      font-family: var(--hs-body);
    }
    .charts {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(20rem, 100%), 1fr));
      gap: 1.25rem;
      animation: hs-chart-in 200ms ease-out both;
    }
    .chart {
      height: 20rem;
      min-width: 0;
    }
    .alert {
      border-radius: 14px;
      padding: 0.9rem 1rem;
    }
    .alert-warning {
      border: 1px solid rgb(245 158 11 / 55%);
      background: rgb(245 158 11 / 12%);
      color: #fcd34d;
    }
    @keyframes hs-chart-in {
      from {
        opacity: 0;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .charts {
        animation: none !important;
      }
    }
  `,
})
export class ResultsChartsComponent implements AfterViewInit {
  readonly statistics = input.required<AnalysisStatistics>();
  readonly dataMode = input.required<DataMode>();

  private readonly destroyRef = inject(DestroyRef);
  private readonly bandChartElement = viewChild.required<ElementRef<HTMLElement>>('bandChart');
  private readonly temperatureChartElement =
    viewChild.required<ElementRef<HTMLElement>>('temperatureChart');

  protected readonly chartError = signal<string | null>(null);
  protected readonly bandChartLabel = computed(
    () =>
      `Bar chart of cells per heat band for ${dataModeLabel(this.dataMode()).toLowerCase()}. Counts are numbers of cells, not area share. The results table lists the same counts.`,
  );
  protected readonly temperatureChartLabel = computed(
    () =>
      `Bar chart of minimum, area-weighted mean, and maximum temperature in degrees Celsius for ${dataModeLabel(this.dataMode()).toLowerCase()}. The results table lists the same values.`,
  );

  private charts: EChartsType[] = [];
  private resizeObserver: ResizeObserver | null = null;
  private viewReady = false;
  private destroyed = false;

  constructor() {
    effect(() => {
      this.statistics();
      this.dataMode();
      if (this.viewReady) {
        void this.render();
      }
    });
    this.destroyRef.onDestroy(() => {
      this.destroyed = true;
      this.resizeObserver?.disconnect();
      this.resizeObserver = null;
      for (const chart of this.charts) {
        chart.dispose();
      }
      this.charts = [];
    });
  }

  ngAfterViewInit(): void {
    this.viewReady = true;
    void this.render();
  }

  private async render(): Promise<void> {
    try {
      // Modular imports keep the chart bundle to bars, grid, title, tooltip,
      // and accessibility support instead of all of ECharts.
      const [core, charts, components, renderers] = await Promise.all([
        import('echarts/core'),
        import('echarts/charts'),
        import('echarts/components'),
        import('echarts/renderers'),
      ]);
      if (this.destroyed) {
        return;
      }
      core.use([
        charts.BarChart,
        components.GridComponent,
        components.TitleComponent,
        components.TooltipComponent,
        components.AriaComponent,
        renderers.CanvasRenderer,
      ]);
      const statistics = this.statistics();
      const mode = this.dataMode();
      this.charts = [
        this.upsertChart(
          core,
          this.charts[0],
          this.bandChartElement().nativeElement,
          bandCountsOption(statistics, mode),
        ),
        this.upsertChart(
          core,
          this.charts[1],
          this.temperatureChartElement().nativeElement,
          temperatureOption(statistics, mode),
        ),
      ];
      this.observeResize();
      this.chartError.set(null);
    } catch {
      if (!this.destroyed) {
        this.chartError.set(
          'The charts could not be drawn in this browser. The results table below lists the same values.',
        );
      }
    }
  }

  private upsertChart(
    core: typeof import('echarts/core'),
    existing: EChartsType | undefined,
    element: HTMLElement,
    option: ReturnType<typeof bandCountsOption>,
  ): EChartsType {
    const chart = existing ?? core.init(element);
    chart.setOption(option, { notMerge: true });
    return chart;
  }

  private observeResize(): void {
    if (this.resizeObserver || typeof ResizeObserver === 'undefined') {
      return;
    }
    this.resizeObserver = new ResizeObserver(() => {
      for (const chart of this.charts) {
        chart.resize();
      }
    });
    this.resizeObserver.observe(this.bandChartElement().nativeElement);
    this.resizeObserver.observe(this.temperatureChartElement().nativeElement);
  }
}
