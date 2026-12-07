import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  Award,
  Clock,
  RefreshCw,
  Sparkles,
  TrendingDown,
} from 'lucide-react';
import { ApiError } from '../../shared/api/client';
import { Alert } from '../../shared/ui/Alert';
import { Badge } from '../../shared/ui/Badge';
import { Button } from '../../shared/ui/Button';
import { Card } from '../../shared/ui/Card';
import { Spinner } from '../../shared/ui/Spinner';
import { analyticsApi } from './analyticsApi';

interface ProjectAnalyticsTabProps {
  projectId: string;
}

export function ProjectAnalyticsTab({ projectId }: ProjectAnalyticsTabProps) {
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ['project-analytics', projectId],
    queryFn: () => analyticsApi.getProjectAnalyticsOverview(projectId),
    enabled: Boolean(projectId),
    retry: false,
  });

  if (isLoading) {
    return (
      <div className="flex justify-center py-12">
        <Spinner />
      </div>
    );
  }

  if (error || !data) {
    return (
      <Alert tone="error">
        {error instanceof ApiError
          ? error.message
          : 'Не удалось загрузить ИИ-аналитику проекта.'}
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      {/* Подсказки ИИ руководителю + режим и кнопка обновления */}
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Sparkles className="h-5 w-5 text-indigo-600" />
              <h2 className="text-base font-semibold text-slate-900">
                Подсказки ИИ руководителю
              </h2>
              <Badge tone={data.aiMode === 'llm' ? 'success' : 'neutral'}>
                {data.aiMode === 'llm' ? 'LLM' : 'Fallback'}
              </Badge>
            </div>
            <p className="text-sm text-slate-700">{data.aiSummary}</p>
          </div>
          <Button
            type="button"
            variant="secondary"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            {isFetching ? <Spinner /> : <RefreshCw className="h-4 w-4" />}
            Обновить анализ
          </Button>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-4">
          <div>
            <p className="text-xs text-slate-500">Всего задач</p>
            <p className="text-lg font-semibold text-slate-900">
              {data.summary.totalTasks}
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-500">Выполнено</p>
            <p className="text-lg font-semibold text-emerald-700">
              {data.summary.completionRate}%
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-500">В срок</p>
            <p className="text-lg font-semibold text-slate-900">
              {data.summary.onTimeRate}%
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-500">Просрочено / Блок</p>
            <p className="text-lg font-semibold text-rose-600">
              {data.summary.overdueTasks} / {data.summary.blockedTasks}
            </p>
          </div>
        </div>
      </Card>

      {/* Лучшие кандидаты и Зона риска */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="p-5">
          <div className="mb-3 flex items-center gap-2">
            <Award className="h-5 w-5 text-emerald-600" />
            <h3 className="text-base font-semibold text-slate-900">
              Лучшие кандидаты
            </h3>
          </div>
          {data.bestPerformers.length === 0 ? (
            <p className="text-sm text-slate-500">Недостаточно данных по задачам.</p>
          ) : (
            <div className="space-y-2.5">
              {data.bestPerformers.map((m) => (
                <div
                  key={m.userId}
                  className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2"
                >
                  <div>
                    <p className="text-sm font-medium text-slate-900">
                      {m.fullName}
                    </p>
                    <p className="text-xs text-slate-500">
                      Выполнено: {m.completedTasks}/{m.totalTasks} · В срок:{' '}
                      {m.onTimeRate}% · Профиль: {m.bestCategory || '—'}
                    </p>
                  </div>
                  <Badge tone="success">{m.score}/100</Badge>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-5">
          <div className="mb-3 flex items-center gap-2">
            <TrendingDown className="h-5 w-5 text-rose-600" />
            <h3 className="text-base font-semibold text-slate-900">Зона риска</h3>
          </div>
          {data.worstPerformers.length === 0 ? (
            <p className="text-sm text-slate-500">Критичных отставаний не выявлено.</p>
          ) : (
            <div className="space-y-2.5">
              {data.worstPerformers.map((m) => (
                <div
                  key={m.userId}
                  className="flex items-center justify-between rounded-lg border border-rose-100 bg-rose-50/50 px-3 py-2"
                >
                  <div>
                    <p className="text-sm font-medium text-slate-900">
                      {m.fullName}
                    </p>
                    <p className="text-xs text-slate-600">
                      Просрочено: {m.overdueTasks} · Заблокировано:{' '}
                      {m.blockedTasks} · Активных: {m.activeTasks}
                    </p>
                  </div>
                  <Badge tone={m.score < 50 ? 'danger' : 'warning'}>
                    {m.score}/100
                  </Badge>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Оптимальное время выдачи задач */}
      <Card className="p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Clock className="h-5 w-5 text-slate-700" />
            <h3 className="text-base font-semibold text-slate-900">
              Оптимальное время выдачи задач
            </h3>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <Badge tone="neutral">{data.bestIssueSchedule.bestDay}</Badge>
            <Badge tone="neutral">{data.bestIssueSchedule.bestTimeWindow}</Badge>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
          {data.bestIssueSchedule.byWeekday.map((d) => (
            <div
              key={d.dayIndex}
              className={`rounded-lg border p-2.5 text-center ${
                d.day === data.bestIssueSchedule.bestDay
                  ? 'border-slate-900 bg-slate-900 text-white'
                  : 'border-slate-200 bg-white text-slate-700'
              }`}
            >
              <p className="text-xs font-medium">{d.day.slice(0, 2)}</p>
              <p className="mt-1 text-sm font-semibold">{d.onTimeRate}%</p>
              <p className="text-[11px] opacity-75">{d.total} зад.</p>
            </div>
          ))}
        </div>
      </Card>

      {/* Классификация задач и узкие места */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="p-5">
          <h3 className="mb-3 text-base font-semibold text-slate-900">
            Классификация задач по категориям
          </h3>
          <div className="space-y-2">
            {data.categories.map((cat) => (
              <div
                key={cat.category}
                className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 text-sm"
              >
                <div>
                  <span className="font-medium text-slate-900">
                    {cat.category}
                  </span>
                  <span className="ml-2 text-xs text-slate-500">
                    ({cat.completed}/{cat.total} выполнено)
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  {cat.overdue > 0 && (
                    <Badge tone="danger">{cat.overdue} проср.</Badge>
                  )}
                  <Badge tone="neutral">{cat.completionRate}%</Badge>
                </div>
              </div>
            ))}
          </div>
        </Card>

        <Card className="p-5">
          <div className="mb-3 flex items-center gap-2">
            <AlertTriangle className="h-5 w-5 text-amber-600" />
            <h3 className="text-base font-semibold text-slate-900">
              Узкие места проекта
            </h3>
          </div>
          {data.bottlenecks.length === 0 ? (
            <Alert tone="success">Явных узких мест не обнаружено.</Alert>
          ) : (
            <div className="space-y-2.5">
              {data.bottlenecks.map((b, idx) => (
                <Alert
                  key={`${b.type}-${idx}`}
                  tone={b.severity === 'high' ? 'error' : 'warning'}
                >
                  <p className="font-medium">{b.title}</p>
                  <p className="text-xs opacity-90">{b.description}</p>
                </Alert>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
