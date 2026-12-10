// One typed function per API endpoint the dashboard uses.

import type { ApiClient } from './client'
import type {
  AccountIn,
  AdvisorBudget,
  AdvisorFinding,
  AdvisorFindingQuery,
  AdvisorProposal,
  AdvisorRun,
  AdvisorRunDetail,
  AdvisorThread,
  AdvisorThreadDetail,
  AdvisorTopic,
  AdvisorTopicIn,
  AdvisorTopicPatch,
  AskIn,
  AskOut,
  AgreementDraftQuery,
  AgreementIn,
  AggregateSizeResult,
  AnswerRequest,
  AnswerResponse,
  ApplicationDetail,
  ApplicationStatus,
  ApplicationSummary,
  ApprovalDecision,
  ApprovalList,
  ApprovalStatus,
  ApproveActionIn,
  ApproveActionOut,
  ApproveTransferOut,
  BankAccount,
  BankFlag,
  CompliancePanel,
  ComplianceDeadline,
  DecisionResponse,
  DraftQueued,
  DraftRequest,
  EmploymentType,
  EntityAction,
  EntityActionStatus,
  EntityIn,
  EntityPlan,
  EntityStanding,
  EntityStatus,
  IntercompanyAgreement,
  LegalEntity,
  LLCProfile,
  LLCProfileIn,
  Opportunity,
  OpportunityStatus,
  OwnerDrawIn,
  Payee,
  PlanRequest,
  Portfolio,
  Presence,
  ProposalDecisionIn,
  ProposalStatus,
  ProposedPlan,
  RecompileResponse,
  RuleIn,
  RunStatus,
  SizeIn,
  SourcingQueued,
  SubmissionRecorded,
  SwarmVersion,
  TimeEntry,
  TimeEntryCreate,
  TimeEntryList,
  Timesheet,
  Transfer,
  TransferRequestIn,
  TransferRule,
  TransferStatus,
  Uuid,
  Workload,
  WorkloadCreate,
  WorkloadDetail,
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
    /** Answer a swarm's clarification question; the task re-runs with the answer. */
    answer: (approvalId: Uuid, body: AnswerRequest) =>
      client.post<AnswerResponse>(`/approvals/${id(approvalId)}/answer`, body),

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
    /** Every operating and policy field of one workload. */
    getWorkload: (workloadId: Uuid) => client.get<WorkloadDetail>(`/workloads/${id(workloadId)}`),
    createWorkload: (body: WorkloadCreate) => client.post<Workload>('/workloads', body),
    updateWorkload: (workloadId: Uuid, body: WorkloadUpdate) =>
      client.patch<WorkloadDetail>(`/workloads/${id(workloadId)}`, body),
    /** PATCH with only the policy fields that change. */
    updatePolicy: (workloadId: Uuid, body: WorkloadPolicyUpdate) =>
      client.patch<WorkloadPolicy>(`/workloads/${id(workloadId)}/policy`, body),
    listLlcProfiles: () => client.get<LLCProfile[]>('/llc-profiles'),
    createLlcProfile: (body: LLCProfileIn) => client.post<LLCProfile>('/llc-profiles', body),
    replaceLlcProfile: (profileId: Uuid, body: LLCProfileIn) =>
      client.put<LLCProfile>(`/llc-profiles/${id(profileId)}`, body),

    // --- applications ------------------------------------------------------
    listApplications: (
      params: { workload_id?: Uuid; status?: ApplicationStatus; limit?: number } = {},
    ) => client.get<ApplicationSummary[]>('/applications', params),
    getApplication: (applicationId: Uuid) =>
      client.get<ApplicationDetail>(`/applications/${id(applicationId)}`),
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

    // --- entities: the affiliation register -------------------------------
    listEntities: (params: { status?: EntityStatus } = {}) =>
      client.get<LegalEntity[]>('/entities', params),
    registerEntity: (body: EntityIn) => client.post<LegalEntity>('/entities', body),
    getStanding: (entityId: Uuid) =>
      client.get<EntityStanding>(`/entities/${id(entityId)}/standing`),
    getAggregateSize: () => client.get<AggregateSizeResult>('/entities/size/aggregate'),
    reviewRegister: (reviewedBy: string) =>
      client.post<LegalEntity[]>('/entities/register-review', { reviewed_by: reviewedBy }),
    recordSize: (entityId: Uuid, body: SizeIn) =>
      client.post<LegalEntity>(`/entities/${id(entityId)}/size`, body),
    recordEin: (entityId: Uuid, ein: string, recordedBy: string) =>
      client.post<LegalEntity>(`/entities/${id(entityId)}/ein`, { ein, recorded_by: recordedBy }),
    verifyEin: (entityId: Uuid, verifiedBy: string) =>
      client.post<LegalEntity>(`/entities/${id(entityId)}/ein/verify`, { verified_by: verifiedBy }),
    linkLlcProfile: (entityId: Uuid, llcProfileId: Uuid, linkedBy: string) =>
      client.post<LegalEntity>(`/entities/${id(entityId)}/llc-profile`, {
        llc_profile_id: llcProfileId,
        linked_by: linkedBy,
      }),

    // --- entities: plans and actions --------------------------------------
    viewPlan: (opportunityId: Uuid, request: PlanRequest = {}) =>
      client.get<EntityPlan>(`/entities/plan/${id(opportunityId)}`, { ...request }),
    proposePlan: (opportunityId: Uuid, request: PlanRequest = {}) =>
      client.post<ProposedPlan>(`/entities/plan/${id(opportunityId)}`, request),
    listEntityActions: (params: { status?: EntityActionStatus; entity_id?: Uuid } = {}) =>
      client.get<EntityAction[]>('/entities/actions', params),
    approveEntityAction: (actionId: Uuid, body: ApproveActionIn) =>
      client.post<ApproveActionOut>(`/entities/actions/${id(actionId)}/approve`, body),
    rejectEntityAction: (actionId: Uuid, rejectedBy: string) =>
      client.post<EntityAction>(`/entities/actions/${id(actionId)}/reject`, {
        rejected_by: rejectedBy,
      }),
    /** The human confirms they did one checklist step themselves. */
    confirmStep: (actionId: Uuid, stepId: string, confirmedBy: string) =>
      client.post<EntityAction>(
        `/entities/actions/${id(actionId)}/steps/${encodeURIComponent(stepId)}/confirm`,
        { confirmed_by: confirmedBy },
      ),

    // --- entities: compliance calendar and intercompany -------------------
    listDeadlines: (params: { entity_id?: Uuid; open_only?: boolean } = {}) =>
      client.get<ComplianceDeadline[]>('/entities/deadlines', params),
    markDeadlineDone: (deadlineId: Uuid, doneBy: string) =>
      client.post<ComplianceDeadline>(`/entities/deadlines/${id(deadlineId)}/done`, {
        done_by: doneBy,
      }),
    listAgreements: (entityId: Uuid) =>
      client.get<IntercompanyAgreement[]>(`/entities/${id(entityId)}/intercompany-agreements`),
    recordAgreement: (entityId: Uuid, body: AgreementIn) =>
      client.post<IntercompanyAgreement>(`/entities/${id(entityId)}/intercompany-agreements`, body),
    draftAgreement: (entityId: Uuid, query: AgreementDraftQuery) =>
      client.get<{ markdown: string }>(
        `/entities/${id(entityId)}/intercompany-agreements/draft`,
        { ...query },
      ),

    // --- treasury ----------------------------------------------------------
    listAccounts: (params: { entity_id?: Uuid } = {}) =>
      client.get<BankAccount[]>('/treasury/accounts', params),
    registerAccount: (body: AccountIn) => client.post<BankAccount>('/treasury/accounts', body),
    verifyAccount: (accountId: Uuid, verifiedBy: string) =>
      client.post<BankAccount>(`/treasury/accounts/${id(accountId)}/verify`, {
        verified_by: verifiedBy,
      }),
    listPayees: (params: { entity_id?: Uuid } = {}) =>
      client.get<Payee[]>('/treasury/payees', params),
    linkPayee: (payeeId: Uuid, accountId: Uuid, linkedBy: string) =>
      client.post<Payee>(`/treasury/payees/${id(payeeId)}/link`, {
        account_id: accountId,
        linked_by: linkedBy,
      }),
    listRules: (params: { entity_id?: Uuid } = {}) =>
      client.get<TransferRule[]>('/treasury/rules', params),
    proposeRule: (body: RuleIn) => client.post<TransferRule>('/treasury/rules', body),
    approveRule: (ruleId: Uuid, approvedBy: string) =>
      client.post<TransferRule>(`/treasury/rules/${id(ruleId)}/approve`, {
        approved_by: approvedBy,
      }),
    pauseRule: (ruleId: Uuid) => client.post<TransferRule>(`/treasury/rules/${id(ruleId)}/pause`),
    listTransfers: (params: { status?: TransferStatus; entity_id?: Uuid } = {}) =>
      client.get<Transfer[]>('/treasury/transfers', params),
    requestTransfer: (body: TransferRequestIn) =>
      client.post<Transfer>('/treasury/transfers', body),
    requestOwnerDraw: (body: OwnerDrawIn) => client.post<Transfer>('/treasury/owner-draws', body),
    approveTransfer: (transferId: Uuid, approvedBy: string) =>
      client.post<ApproveTransferOut>(`/treasury/transfers/${id(transferId)}/approve`, {
        approved_by: approvedBy,
      }),
    rejectTransfer: (transferId: Uuid, rejectedBy: string) =>
      client.post<Transfer>(`/treasury/transfers/${id(transferId)}/reject`, {
        rejected_by: rejectedBy,
      }),
    listFlags: () => client.get<BankFlag[]>('/treasury/flags'),

    // --- advisor: research, findings, proposals, chat ----------------------
    // Nothing here changes Chimera; accepting a proposal only records a brief.
    getAdvisorBudget: () => client.get<AdvisorBudget>('/advisor/budget'),
    listAdvisorTopics: () => client.get<AdvisorTopic[]>('/advisor/topics'),
    createAdvisorTopic: (body: AdvisorTopicIn) => client.post<AdvisorTopic>('/advisor/topics', body),
    updateAdvisorTopic: (topicId: Uuid, body: AdvisorTopicPatch) =>
      client.patch<AdvisorTopic>(`/advisor/topics/${id(topicId)}`, body),
    deleteAdvisorTopic: (topicId: Uuid) =>
      client.request<null>('DELETE', `/advisor/topics/${id(topicId)}`),
    listAdvisorRuns: (params: { topic_id?: Uuid; status?: RunStatus; limit?: number } = {}) =>
      client.get<AdvisorRun[]>('/advisor/runs', params),
    /** 202 queued; 503 when the advisor is off; 409 when today's cap is reached. */
    startAdvisorRun: (topicId: Uuid, requestedBy: string) =>
      client.post<AdvisorRun>('/advisor/runs', { topic_id: topicId, requested_by: requestedBy }),
    getAdvisorRun: (runId: Uuid) => client.get<AdvisorRunDetail>(`/advisor/runs/${id(runId)}`),
    listAdvisorFindings: (params: AdvisorFindingQuery = {}) =>
      client.get<AdvisorFinding[]>('/advisor/findings', { ...params }),
    getAdvisorFinding: (findingId: Uuid) =>
      client.get<AdvisorFinding>(`/advisor/findings/${id(findingId)}`),
    promoteFinding: (findingId: Uuid, promotedBy: string) =>
      client.post<AdvisorProposal>(`/advisor/findings/${id(findingId)}/promote`, {
        promoted_by: promotedBy,
      }),
    listAdvisorProposals: (
      params: { status?: ProposalStatus; touches_invariant?: boolean; limit?: number } = {},
    ) => client.get<AdvisorProposal[]>('/advisor/proposals', params),
    getAdvisorProposal: (proposalId: Uuid) =>
      client.get<AdvisorProposal>(`/advisor/proposals/${id(proposalId)}`),
    decideProposal: (proposalId: Uuid, body: ProposalDecisionIn) =>
      client.post<AdvisorProposal>(`/advisor/proposals/${id(proposalId)}/decision`, body),
    /** The implementation brief (Markdown) of an accepted proposal; 409 before that. */
    getProposalBrief: async (proposalId: Uuid): Promise<string> => {
      const body = await client.get<unknown>(`/advisor/proposals/${id(proposalId)}/brief`)
      // The client parses JSON-looking bodies; a brief is always shown as text.
      return typeof body === 'string' ? body : JSON.stringify(body, null, 2)
    },
    askAdvisor: (body: AskIn) => client.post<AskOut>('/advisor/ask', body),
    listAdvisorThreads: (params: { limit?: number } = {}) =>
      client.get<AdvisorThread[]>('/advisor/threads', params),
    getAdvisorThread: (threadId: Uuid) =>
      client.get<AdvisorThreadDetail>(`/advisor/threads/${id(threadId)}`),
  }
}

export type Services = ReturnType<typeof createServices>
