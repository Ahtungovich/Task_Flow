import { apiRequest } from '../../shared/api/client';
import { TaskPriority } from '../../shared/types/domain';

export type AiMode = 'llm' | 'fallback';
export type LoadLevel = 'low' | 'medium' | 'high';
export type DeadlineRisk = 'low' | 'medium' | 'high';
export type BottleneckSeverity = 'low' | 'medium' | 'high';

export interface CategoryStatItem {
  category: string;
  total: number;
  completed: number;
  onTime: number;
  avgHours: number | null;
  efficiencyScore: number;
}

export interface MemberRatingItem {
  userId: string;
  fullName: string;
  username: string;
  avatar: string | null;
  role: string;
  score: number;
  totalTasks: number;
  completedTasks: number;
  activeTasks: number;
  blockedTasks: number;
  overdueTasks: number;
  upcomingDeadlines7d: number;
  loadLevel: LoadLevel;
  completionRate: number;
  onTimeRate: number;
  avgCompletionHours: number | null;
  bestCategory: string | null;
  weakCategory: string | null;
  categoryStats: CategoryStatItem[];
  bestIssueDay: string;
  bestIssueWindow: string;
}

export interface CategoryOverviewItem {
  category: string;
  total: number;
  completed: number;
  inProgress: number;
  overdue: number;
  completionRate: number;
  avgHours: number | null;
}

export interface WeekdayStatItem {
  day: string;
  dayIndex: number;
  total: number;
  onTime: number;
  onTimeRate: number;
}

export interface TimeWindowStatItem {
  window: string;
  total: number;
  onTime: number;
  onTimeRate: number;
}

export interface BestIssueSchedule {
  bestDay: string;
  bestTimeWindow: string;
  byWeekday: WeekdayStatItem[];
  byTimeWindow: TimeWindowStatItem[];
}

export interface BottleneckItem {
  type: string;
  severity: BottleneckSeverity;
  title: string;
  description: string;
  affectedCount: number;
}

export interface AnalyticsSummary {
  totalTasks: number;
  completedTasks: number;
  activeTasks: number;
  overdueTasks: number;
  blockedTasks: number;
  unassignedTasks: number;
  completionRate: number;
  onTimeRate: number;
  avgCompletionHours: number | null;
}

export interface ProjectAnalyticsOverviewResponse {
  aiMode: AiMode;
  aiSummary: string;
  summary: AnalyticsSummary;
  memberRatings: MemberRatingItem[];
  bestPerformers: MemberRatingItem[];
  worstPerformers: MemberRatingItem[];
  categories: CategoryOverviewItem[];
  bestIssueSchedule: BestIssueSchedule;
  bottlenecks: BottleneckItem[];
}

export interface RecommendAssigneeRequestPayload {
  title: string;
  description?: string;
  priority?: TaskPriority;
  deadline?: string | null;
  labelIds?: string[];
  assigneeId?: string | null;
}

export interface CandidatePersonalForecast {
  optimalIssueDay: string;
  optimalIssueWindow: string;
  estimatedHours: number;
  recommendedDeadline: string | null;
  recommendedDeadlineDays: number;
  deadlineRisk: DeadlineRisk;
  deadlineWarning: string | null;
}

export interface AssigneeCandidateItem {
  userId: string;
  fullName: string;
  username: string;
  avatar: string | null;
  role: string;
  matchScore: number;
  overallRating: number;
  categoryStats: CategoryStatItem;
  currentLoad: {
    activeTasks: number;
    overdueTasks: number;
    upcomingDeadlines7d: number;
    loadLevel: LoadLevel;
  };
  reason: string;
  personalForecast: CandidatePersonalForecast;
  isSelected: boolean;
}

export interface RecommendAssigneeResponse {
  aiMode: AiMode;
  detectedCategory: string;
  categoryConfidence: number;
  recommendations: AssigneeCandidateItem[];
  selectedCandidate: AssigneeCandidateItem | null;
  deadlineWarning: string | null;
}

export const analyticsApi = {
  getProjectAnalyticsOverview(
    projectId: string,
  ): Promise<ProjectAnalyticsOverviewResponse> {
    return apiRequest<ProjectAnalyticsOverviewResponse>(
      `/projects/${projectId}/analytics/overview`,
    );
  },

  recommendTaskAssignee(
    projectId: string,
    payload: RecommendAssigneeRequestPayload,
  ): Promise<RecommendAssigneeResponse> {
    return apiRequest<RecommendAssigneeResponse>(
      `/projects/${projectId}/analytics/recommend-assignee`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  },
};
