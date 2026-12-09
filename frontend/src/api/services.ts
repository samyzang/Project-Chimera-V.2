// One typed function per API endpoint the dashboard uses.

import type { ApiClient } from './client'
import type {
  ApprovalDecision,
  ApprovalList,
  ApprovalStatus,
  CompliancePanel,
  DecisionResponse,
  DraftQueued,
  DraftRequest,
  EmploymentType,
  LLCProfile,
  LLCProfileIn,
  Opportunity,
  OpportunityStatus,
  Portfolio,
  Presence,
  RecompileResponse,
  SourcingQueued,
  SubmissionRecorded,
  SwarmVersion,
  TimeEntry,
  TimeEntryCreate,
  TimeEntryList,
  Timesheet,
  Uuid,
  Workload,
  WorkloadCreate,
  WorkloadPolicy,
  WorkloadPolicyUpdate,
  WorkloadStatus,
  WorkloadUpdate,
} from './types'
import {
  submissionBlocker,
  SubmissionNotConfirmedError,
  type SubmissionConfirmation,
} from '../lib/submission'

const id = (value: Uuid): string => encodeURIComponent(value)

export function createServices(client: ApiClient) {
  return {
    // --- approvals ---------------------------------------------------------
    listApprovals: (params: { status?: ApprovalStatus; workload_id?: Uuid; limit?: number } = {}) =>
      client.get<ApprovalList>('/approvals', params),
    decide: (approvalId: Uuid, decision: ApprovalDecision) =>
      client.post<DecisionResponse>(`/approvals/${id(approvalId)}/decision`, decision),

    // --- opportunities and sourcing ---------------------------------------
    listOpportunities: (
      params: { status?: OpportunityStatus; employment_type?: EmploymentType; limit?: number } = {},
    ) => client.get<Opportunity[]>('/opportunities', params),
    setOpportunityStatus: (opportunityId: Uuid, status: OpportunityStatus) =>
      client.patch<Opportunity>(`/opportunities/${id(opportunityId)}`, { status }),
    runSourcing: () => client.post<SourcingQueued>('/sourcing/run'),

    // --- workloads and LLC profiles ---------------------------------------
    listWorkloads: (params: { status?: WorkloadStatus } = {}) =>
      client.get<Workload[]>('/workloads', params),
    createWorkload: (body: WorkloadCreate) => client.post<Workload>('/workloads', body),
    updateWorkload: (workloadId: Uuid, body: WorkloadUpdate) =>
      client.patch<Workload>(`/workloads/${id(workloadId)}`, body),
    /** PATCH with only the fields that change; an empty body changes nothing and
     *  returns the full policy (there is no GET for it). */
    updatePolicy: (workloadId: Uuid, body: WorkloadPolicyUpdate) =>
      client.patch<WorkloadPolicy>(`/workloads/${id(workloadId)}/policy`, body),
    readPolicy: (workloadId: Uuid) =>
      client.patch<WorkloadPolicy>(`/workloads/${id(workloadId)}/policy`, {}),
    listLlcProfiles: () => client.get<LLCProfile[]>('/llc-profiles'),
    createLlcProfile: (body: LLCProfileIn) => client.post<LLCProfile>('/llc-profiles', body),
    replaceLlcProfile: (profileId: Uuid, body: LLCProfileIn) =>
      client.put<LLCProfile>(`/llc-profiles/${id(profileId)}`, body),

    // --- applications ------------------------------------------------------
    requestDraft: (body: DraftRequest) => client.post<DraftQueued>('/applications/draft', body),
    /** Records that the user submitted it themselves. Never sends without confirmation. */
    markSubmitted: async (confirmation: SubmissionConfirmation) => {
      const blocker = submissionBlocker(confirmation)
      if (blocker) throw new SubmissionNotConfirmedError(blocker)
      return client.post<SubmissionRecorded>(
        `/applications/${id(confirmation.applicationId.trim())}/submitted`,
        { confirmed: true },
      )
    },

    // --- swarm -------------------------------------------------------------
    listSwarmVersions: (workloadId: Uuid) =>
      client.get<SwarmVersion[]>(`/swarm/${id(workloadId)}/versions`),
    approveSwarmVersion: (configId: Uuid) =>
      client.post<SwarmVersion>(`/swarm/versions/${id(configId)}/approve`),
    recompileSwarm: (workloadId: Uuid) =>
      client.post<RecompileResponse>(`/swarm/${id(workloadId)}/recompile`),

    // --- presence, ledger, compliance -------------------------------------
    getPresence: () => client.get<Presence>('/presence'),
    listTimeEntries: (params: { from?: string; to?: string; workload_id?: Uuid } = {}) =>
      client.get<TimeEntryList>('/time-entries', params),
    createTimeEntry: (body: TimeEntryCreate) => client.post<TimeEntry>('/time-entries', body),
    getTimesheet: (workloadId: Uuid, from: string, to: string) =>
      client.get<Timesheet>(`/workloads/${id(workloadId)}/timesheet`, { from, to }),
    getCompliance: () => client.get<CompliancePanel>('/compliance'),
    getPortfolio: () => client.get<Portfolio>('/dashboard/portfolio'),
  }
}

export type Services = ReturnType<typeof createServices>
