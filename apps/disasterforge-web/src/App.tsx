import React, { useState, useEffect, useLayoutEffect, createContext, useContext } from 'react';
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  useParams,
  useNavigate,
  Link,
  useLocation
} from 'react-router-dom';
import {
  LayoutDashboard,
  FolderGit2,
  FileText,
  Layers,
  CalendarCheck,
  Cpu,
  BookOpen,
  ShieldCheck,
  RefreshCw,
  Database,
  Terminal,
  Activity,
  AlertCircle,
  Users,
  LogOut,
  Plus,
  Trash2,
  Building2,
  Lock,
  UserPlus,
  Settings,
  Check,
  Archive,
  ChevronRight,
  User,
  Brain,
  CheckCircle,
  XCircle,
  History,
  Eye,
  Edit,
  AppWindow
} from 'lucide-react';
import { apiService } from './services/api';
import ApplicationWorkspace from './application-workspace/ApplicationWorkspace';
import ArchitectureWorkspace from './architecture-workspace/ArchitectureWorkspace';
import PlanningWorkspace from './planning-workspace/PlanningWorkspace';
import LandingPage from './landing/LandingPage';
import type {
  UserResponse,
  OrganizationResponse,
  ProjectResponse,
  OrganizationMemberResponse,
  ProjectMemberResponse,
  RequirementResponse,
  RequirementGenerationResponse,
  ProjectActorResponse,
  UseCaseResponse,
  UserStoryResponse
} from './services/api';

// =====================================================================
// AUTHENTICATION CONTEXT & PROVIDER
// =====================================================================

interface AuthContextType {
  user: UserResponse | null;
  loading: boolean;
  login: (token: string) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | null>(null);

function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();
  const location = useLocation();

  const refreshUser = async () => {
    if (localStorage.getItem('token')) {
      try {
        const u = await apiService.getMe();
        setUser(u);
      } catch (err) {
        console.error('Failed to load session user', err);
        localStorage.removeItem('token');
        setUser(null);
      }
    } else {
      setUser(null);
    }
  };

  useEffect(() => {
    const initAuth = async () => {
      await refreshUser();
      setLoading(false);
    };
    initAuth();
  }, []);

  const login = async (token: string) => {
    localStorage.setItem('token', token);
    await refreshUser();
  };

  const logout = () => {
    localStorage.removeItem('token');
    navigate('/', { replace: true });
  };

  useLayoutEffect(() => {
    if (location.pathname === '/' && !localStorage.getItem('token')) {
      setUser(null);
    }
  }, [location.pathname]);

  const value = {
    user,
    loading,
    login,
    logout,
    refreshUser
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// Protected Route Guard
function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-[#070a13] flex items-center justify-center text-slate-300">
        <div className="flex flex-col items-center space-y-4">
          <RefreshCw className="h-8 w-8 text-blue-500 animate-spin" />
          <p className="text-sm font-mono text-slate-400">Loading DisasterForge session...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return <>{children}</>;
}

// Public landing route. Adapts CTAs to the current session but never
// forces a redirect, so visitors can read about the platform first.
function LandingRoute() {
  const { user } = useAuth();
  return <LandingPage isAuthenticated={!!user} />;
}

// =====================================================================
// LAYOUT: APP CONTAINER
// =====================================================================

function AppLayout() {
  const { logout, user } = useAuth();
  const [apiVersion, setApiVersion] = useState<string>('0.1.0');
  const [backendStatus, setBackendStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [databaseStatus, setDatabaseStatus] = useState<'checking' | 'connected' | 'disconnected'>('checking');
  const [isRefreshing, setIsRefreshing] = useState(false);
  const location = useLocation();

  const checkStatus = async () => {
    setIsRefreshing(true);
    try {
      const health = await apiService.getHealth();
      setBackendStatus('online');
      setApiVersion(health.version);

      try {
        const ready = await apiService.getReady();
        if (ready.database === 'connected') {
          setDatabaseStatus('connected');
        } else {
          setDatabaseStatus('disconnected');
        }
      } catch {
        setDatabaseStatus('disconnected');
      }
    } catch {
      setBackendStatus('offline');
      setDatabaseStatus('disconnected');
    } finally {
      setIsRefreshing(false);
    }
  };

  useEffect(() => {
    checkStatus();
    const interval = setInterval(checkStatus, 20000);
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="flex min-h-screen bg-[#070a13] text-[#f3f4f6]">
      {/* Sidebar */}
      <aside className="w-64 bg-[#0c101f] border-r border-[#1e293b] flex flex-col shrink-0">
        {/* Header */}
        <div className="p-6 border-b border-[#1e293b] flex items-center space-x-3">
          <div className="p-2 bg-blue-600/20 text-blue-500 rounded-lg">
            <Terminal className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-wider text-white">DisasterForge</h1>
            <p className="text-[10px] text-slate-400 font-mono">v{apiVersion}</p>
          </div>
        </div>

        {/* Sidebar Nav */}
        <nav className="flex-1 px-4 py-6 space-y-1.5">
          <Link
            to="/dashboard"
            className={`flex items-center space-x-3 px-4 py-3 rounded-lg text-sm font-medium transition-all ${
              location.pathname === '/dashboard'
                ? 'bg-blue-600 text-white shadow-lg shadow-blue-600/20'
                : 'text-slate-400 hover:bg-slate-800/40 hover:text-slate-200'
            }`}
          >
            <LayoutDashboard className="h-5 w-5" />
            <span>Dashboard</span>
          </Link>

          <Link
            to="/organizations"
            className={`flex items-center space-x-3 px-4 py-3 rounded-lg text-sm font-medium transition-all ${
              location.pathname.startsWith('/organizations')
                ? 'bg-blue-600 text-white shadow-lg shadow-blue-600/20'
                : 'text-slate-400 hover:bg-slate-800/40 hover:text-slate-200'
            }`}
          >
            <Building2 className="h-5 w-5" />
            <span>Organizations</span>
          </Link>
        </nav>

        {/* POC Banner */}
        <div className="p-4 mx-4 mb-4 rounded-lg bg-amber-950/20 border border-amber-900/40">
          <div className="flex items-start space-x-2">
            <AlertCircle className="h-5 w-5 text-amber-500 shrink-0 mt-0.5" />
            <div>
              <p className="text-xs font-semibold text-amber-400">FloodShield POC</p>
              <p className="text-[10px] text-amber-200/70 mt-1 leading-relaxed">
                PoC flood management environment scaffolded using DisasterForge platform layers.
              </p>
            </div>
          </div>
        </div>

        {/* Profile Footer */}
        <div className="p-4 border-t border-[#1e293b] bg-[#090d1a] flex items-center justify-between">
          <div className="flex items-center space-x-3 overflow-hidden">
            <div className="h-8 w-8 rounded-full bg-blue-600/20 border border-blue-500/30 flex items-center justify-center shrink-0">
              <User className="h-4 w-4 text-blue-400" />
            </div>
            <div className="min-w-0">
              <p className="text-xs font-semibold text-white truncate">{user?.name}</p>
              <p className="text-[10px] text-slate-400 truncate">{user?.email}</p>
            </div>
          </div>
          <button
            onClick={logout}
            title="Log Out"
            className="p-1.5 rounded hover:bg-red-500/20 text-slate-400 hover:text-red-400 transition-colors shrink-0"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </aside>

      {/* Main Body */}
      <div className="flex-1 flex flex-col overflow-y-auto">
        {/* Global Top Header */}
        <header className="h-16 border-b border-[#1e293b] bg-[#0c101f]/80 backdrop-blur-md px-8 flex items-center justify-between sticky top-0 z-10">
          <div className="flex items-center space-x-4">
            <span className="px-2 py-0.5 text-[10px] uppercase font-semibold font-mono rounded bg-slate-800 text-slate-300 border border-slate-700">
              Sprint 1 Active
            </span>
          </div>

          <div className="flex items-center space-x-6">
            {/* API Status */}
            <div className="flex items-center space-x-2 text-xs">
              <Activity className="h-4 w-4 text-slate-400" />
              <span className="text-slate-400 font-mono">API:</span>
              <div className="flex items-center space-x-1.5">
                <span className={`h-2.5 w-2.5 rounded-full ${
                  backendStatus === 'online' ? 'bg-emerald-500 animate-pulse' :
                  backendStatus === 'offline' ? 'bg-red-500' : 'bg-amber-500 animate-pulse'
                }`} />
                <span className={`font-semibold ${
                  backendStatus === 'online' ? 'text-emerald-400' :
                  backendStatus === 'offline' ? 'text-red-400' : 'text-amber-400'
                }`}>
                  {backendStatus === 'online' ? 'Online' :
                   backendStatus === 'offline' ? 'Offline' : 'Checking'}
                </span>
              </div>
            </div>

            {/* DB Status */}
            <div className="flex items-center space-x-2 text-xs">
              <Database className="h-4 w-4 text-slate-400" />
              <span className="text-slate-400 font-mono">Postgres:</span>
              <div className="flex items-center space-x-1.5">
                <span className={`h-2.5 w-2.5 rounded-full ${
                  databaseStatus === 'connected' ? 'bg-emerald-500 animate-pulse' :
                  databaseStatus === 'disconnected' ? 'bg-red-500' : 'bg-amber-500 animate-pulse'
                }`} />
                <span className={`font-semibold ${
                  databaseStatus === 'connected' ? 'text-emerald-400' :
                  databaseStatus === 'disconnected' ? 'text-red-400' : 'text-amber-400'
                }`}>
                  {databaseStatus === 'connected' ? 'Connected' :
                   databaseStatus === 'disconnected' ? 'Disconnected' : 'Checking'}
                </span>
              </div>
            </div>

            <button
              onClick={checkStatus}
              disabled={isRefreshing}
              className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 disabled:opacity-50 transition-colors"
            >
              <RefreshCw className={`h-4 w-4 ${isRefreshing ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </header>

        {/* Router child slot */}
        <main className="flex-1 p-8">
          <Routes>
            <Route path="dashboard" element={<DashboardView />} />
            <Route path="organizations" element={<OrganizationsView />} />
            <Route path="organizations/:orgId" element={<OrganizationDetailsView />} />
            <Route path="projects/:projectId" element={<ProjectWorkspaceView />} />
            <Route path="*" element={<Navigate to="dashboard" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

// =====================================================================
// VIEW: DASHBOARD
// =====================================================================

function DashboardView() {
  const [orgs, setOrgs] = useState<OrganizationResponse[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchOrgs = async () => {
      try {
        const list = await apiService.listOrganizations();
        setOrgs(list);
      } catch (err) {
        console.error(err);
      } finally {
        setLoading(false);
      }
    };
    fetchOrgs();
  }, []);

  return (
    <div className="space-y-8 max-w-5xl">
      {/* Banner */}
      <div className="relative rounded-2xl bg-gradient-to-r from-blue-950 via-slate-900 to-indigo-950 border border-blue-900/40 p-8 shadow-xl">
        <div className="absolute top-4 right-4 text-blue-500/10">
          <Terminal className="h-32 w-32" />
        </div>
        <h3 className="text-2xl font-extrabold text-white leading-tight md:text-3xl">
          DisasterForge Workspace
        </h3>
        <p className="text-blue-200 mt-2 max-w-2xl text-sm md:text-base leading-relaxed">
          An AI-Assisted Software Engineering Platform for Rapid Disaster Response Application Development. Build schemas, organize developers, and scaffold resilient components.
        </p>
        <div className="mt-6 flex space-x-3">
          <span className="px-3 py-1 bg-blue-500/10 border border-blue-500/30 rounded-full text-xs text-blue-300 font-medium">
            Sprint 1 Active: Authorization & Teams
          </span>
          <span className="px-3 py-1 bg-indigo-500/10 border border-indigo-500/30 rounded-full text-xs text-indigo-300 font-medium">
            Multi-Tenant Isolation
          </span>
        </div>
      </div>

      {/* Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6 md:col-span-2">
          <div className="flex items-center justify-between mb-4">
            <h4 className="text-lg font-bold text-white flex items-center space-x-2">
              <Building2 className="h-5 w-5 text-blue-500" />
              <span>Your Organizations</span>
            </h4>
            <Link to="/organizations" className="text-xs text-blue-400 hover:underline flex items-center space-x-1">
              <span>Manage all</span>
              <ChevronRight className="h-3 w-3" />
            </Link>
          </div>
          {loading ? (
            <div className="py-8 text-center text-slate-500 font-mono text-xs">Loading organizations...</div>
          ) : orgs.length === 0 ? (
            <div className="py-8 text-center bg-slate-900/20 rounded border border-dashed border-slate-800 p-6">
              <p className="text-sm text-slate-400">You are not a member of any organization.</p>
              <Link
                to="/organizations"
                className="mt-3 inline-flex items-center space-x-2 bg-blue-600 hover:bg-blue-700 text-white text-xs px-3 py-1.5 rounded font-medium transition-colors"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Create Organization</span>
              </Link>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {orgs.map((org) => (
                <Link
                  key={org.id}
                  to={`/organizations/${org.id}`}
                  className="p-4 bg-slate-900/40 hover:bg-slate-900/80 border border-slate-800 rounded-lg block transition-all hover:scale-[1.01]"
                >
                  <p className="font-semibold text-white text-sm truncate">{org.name}</p>
                  <p className="text-xs text-slate-400 mt-1 line-clamp-2 min-h-[2rem]">
                    {org.description || 'No description provided.'}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
          <h4 className="text-lg font-bold text-white mb-4 flex items-center space-x-2">
            <ShieldCheck className="h-5 w-5 text-emerald-500" />
            <span>Sprint 1 Status</span>
          </h4>
          <ul className="space-y-3.5 text-xs text-slate-300 font-mono">
            <li className="flex items-center justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400">Argon2id Hashing:</span>
              <span className="text-emerald-400 font-semibold">Enabled</span>
            </li>
            <li className="flex items-center justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400">JWT Authentication:</span>
              <span className="text-emerald-400 font-semibold">Enabled</span>
            </li>
            <li className="flex items-center justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400">RBAC Controls:</span>
              <span className="text-emerald-400 font-semibold">Enabled</span>
            </li>
            <li className="flex items-center justify-between pb-2">
              <span className="text-slate-400">DB Schema (Alembic):</span>
              <span className="text-emerald-400 font-semibold">Synced</span>
            </li>
          </ul>
        </div>
      </div>
    </div>
  );
}

// =====================================================================
// VIEW: ORGANIZATIONS LIST
// =====================================================================

function OrganizationsView() {
  const [orgs, setOrgs] = useState<OrganizationResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');

  const loadOrgs = async () => {
    try {
      const list = await apiService.listOrganizations();
      setOrgs(list);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrgs();
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!name.trim()) return;

    try {
      await apiService.createOrganization(name, description);
      setName('');
      setDescription('');
      setIsModalOpen(false);
      loadOrgs();
    } catch (err: any) {
      setError(err.message || 'Failed to create organization');
    }
  };

  return (
    <div className="max-w-5xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-white">Organizations</h2>
          <p className="text-sm text-slate-400 mt-1">
            Create or access multi-tenant workspaces representing separate response commands.
          </p>
        </div>
        <button
          onClick={() => setIsModalOpen(true)}
          className="flex items-center space-x-2 bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-semibold transition-colors"
        >
          <Plus className="h-4 w-4" />
          <span>New Organization</span>
        </button>
      </div>

      {loading ? (
        <div className="py-16 text-center text-slate-500 font-mono text-sm">Loading organizations...</div>
      ) : orgs.length === 0 ? (
        <div className="text-center py-20 bg-[#0c101f] border border-[#1e293b] rounded-xl">
          <Building2 className="h-12 w-12 text-slate-500 mx-auto mb-4" />
          <h3 className="text-lg font-semibold text-white">No organizations found</h3>
          <p className="text-sm text-slate-400 mt-2 max-w-sm mx-auto">
            Get started by creating a new organization command room.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {orgs.map((org) => (
            <div key={org.id} className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6 flex flex-col justify-between">
              <div>
                <h3 className="text-lg font-bold text-white">{org.name}</h3>
                <p className="text-sm text-slate-400 mt-2 min-h-[3rem] line-clamp-3">
                  {org.description || 'No description provided.'}
                </p>
              </div>
              <div className="mt-6 flex items-center justify-between border-t border-slate-900 pt-4">
                <span className="text-[10px] text-slate-500 font-mono">
                  Created {new Date(org.created_at).toLocaleDateString()}
                </span>
                <Link
                  to={`/organizations/${org.id}`}
                  className="inline-flex items-center space-x-1.5 text-xs font-semibold text-blue-400 hover:text-blue-300"
                >
                  <span>Open workspace</span>
                  <ChevronRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Create Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-md p-6 shadow-2xl relative">
            <h3 className="text-lg font-bold text-white mb-4">Create Organization</h3>
            {error && (
              <div className="mb-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded flex items-center space-x-2">
                <AlertCircle className="h-4 w-4" />
                <span>{error}</span>
              </div>
            )}
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Organization Name
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. State Disaster Response Authority"
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none transition-colors"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Description (Optional)
                </label>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Summarize the jurisdiction or response division..."
                  rows={3}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none transition-colors resize-none"
                />
              </div>
              <div className="flex items-center justify-end space-x-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  className="text-xs font-semibold text-slate-400 hover:text-slate-200 px-3 py-2"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs px-4 py-2 rounded font-semibold transition-colors"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

// =====================================================================
// VIEW: ORGANIZATION DETAILS (Projects & Members)
// =====================================================================

function OrganizationDetailsView() {
  const { orgId } = useParams<{ orgId: string }>();
  const navigate = useNavigate();
  const [org, setOrg] = useState<OrganizationResponse | null>(null);
  const [projects, setProjects] = useState<ProjectResponse[]>([]);
  const [members, setMembers] = useState<OrganizationMemberResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [isUpdating, setIsUpdating] = useState(false);
  const [orgName, setOrgName] = useState('');
  const [orgDesc, setOrgDesc] = useState('');

  // Modals
  const [isProjectModalOpen, setIsProjectModalOpen] = useState(false);
  const [isMemberModalOpen, setIsMemberModalOpen] = useState(false);

  // New Project State
  const [projName, setProjName] = useState('');
  const [projDesc, setProjDesc] = useState('');
  const [disasterType, setDisasterType] = useState('flood');
  const [projError, setProjError] = useState('');

  // New Member State
  const [memberUserId, setMemberUserId] = useState('');
  const [memberRole, setMemberRole] = useState('MEMBER');
  const [memberError, setMemberError] = useState('');

  const loadData = async () => {
    if (!orgId) return;
    try {
      const details = await apiService.getOrganization(orgId);
      setOrg(details);
      setOrgName(details.name);
      setOrgDesc(details.description || '');

      const projs = await apiService.listProjects(orgId);
      setProjects(projs);

      const mems = await apiService.listOrganizationMembers(orgId);
      setMembers(mems);
    } catch (err: any) {
      console.error(err);
      navigate('/organizations');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [orgId]);

  const handleUpdateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orgId || !orgName.trim()) return;
    setIsUpdating(true);
    try {
      const updated = await apiService.updateOrganization(orgId, orgName, orgDesc);
      setOrg(updated);
      alert('Organization updated successfully.');
    } catch (err: any) {
      alert(err.message || 'Failed to update organization');
    } finally {
      setIsUpdating(false);
    }
  };

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    setProjError('');
    if (!orgId || !projName.trim()) return;

    try {
      await apiService.createProject(projName, projDesc, disasterType, orgId);
      setProjName('');
      setProjDesc('');
      setIsProjectModalOpen(false);
      loadData();
    } catch (err: any) {
      setProjError(err.message || 'Failed to create project');
    }
  };

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    setMemberError('');
    if (!orgId || !memberUserId.trim()) return;

    try {
      await apiService.addOrganizationMember(orgId, memberUserId.trim(), memberRole);
      setMemberUserId('');
      setIsMemberModalOpen(false);
      loadData();
    } catch (err: any) {
      setMemberError(err.message || 'Failed to add member');
    }
  };

  const handleRemoveMember = async (userId: string) => {
    if (!orgId) return;
    if (!confirm('Are you sure you want to remove this member from the organization?')) return;

    try {
      await apiService.removeOrganizationMember(orgId, userId);
      loadData();
    } catch (err: any) {
      alert(err.message || 'Failed to remove member');
    }
  };

  const handleUpdateMemberRole = async (userId: string, currentRole: string) => {
    if (!orgId) return;
    const roles: ('OWNER' | 'ADMIN' | 'MEMBER')[] = ['OWNER', 'ADMIN', 'MEMBER'];
    const nextRole = roles[(roles.indexOf(currentRole as any) + 1) % roles.length];

    try {
      await apiService.updateOrganizationMember(orgId, userId, nextRole);
      loadData();
    } catch (err: any) {
      alert(err.message || 'Failed to update member role');
    }
  };

  if (loading) {
    return <div className="py-16 text-center text-slate-500 font-mono text-sm">Loading details...</div>;
  }

  if (!org) return null;

  return (
    <div className="max-w-5xl space-y-8">
      {/* Header and Back navigation */}
      <div className="flex items-center space-x-3 text-xs text-slate-400">
        <Link to="/organizations" className="hover:underline hover:text-slate-200">Organizations</Link>
        <ChevronRight className="h-3 w-3" />
        <span className="text-slate-200 font-medium">{org.name}</span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
        {/* Settings Panel */}
        <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6 h-fit space-y-6">
          <h3 className="text-lg font-bold text-white flex items-center space-x-2 border-b border-slate-900 pb-3">
            <Settings className="h-5 w-5 text-slate-400" />
            <span>Organization Settings</span>
          </h3>
          <form onSubmit={handleUpdateOrg} className="space-y-4">
            <div>
              <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
                Name
              </label>
              <input
                type="text"
                required
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none transition-colors"
              />
            </div>
            <div>
              <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
                Description
              </label>
              <textarea
                value={orgDesc}
                onChange={(e) => setOrgDesc(e.target.value)}
                rows={4}
                className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none transition-colors resize-none"
              />
            </div>
            <button
              type="submit"
              disabled={isUpdating}
              className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs py-2 rounded font-semibold transition-colors flex items-center justify-center space-x-2"
            >
              <Check className="h-4 w-4" />
              <span>{isUpdating ? 'Saving...' : 'Save Settings'}</span>
            </button>
          </form>
        </div>

        {/* Dashboard Panels */}
        <div className="lg:col-span-2 space-y-8">
          {/* Projects Section */}
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-lg font-bold text-white flex items-center space-x-2">
                <FolderGit2 className="h-5 w-5 text-blue-500" />
                <span>Projects ({projects.length})</span>
              </h4>
              <button
                onClick={() => setIsProjectModalOpen(true)}
                className="flex items-center space-x-1.5 bg-blue-600/10 hover:bg-blue-600/25 border border-blue-500/20 text-blue-400 text-xs px-2.5 py-1.5 rounded font-semibold transition-all"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add Project</span>
              </button>
            </div>

            {projects.length === 0 ? (
              <div className="text-center py-10 bg-slate-900/10 rounded border border-dashed border-slate-800">
                <p className="text-xs text-slate-400">No projects generated under this organization yet.</p>
              </div>
            ) : (
              <div className="space-y-3">
                {projects.map((proj) => (
                  <div
                    key={proj.id}
                    className="p-4 bg-slate-900/30 hover:bg-slate-900/60 border border-slate-800 rounded-lg flex items-center justify-between transition-all"
                  >
                    <div>
                      <div className="flex items-center space-x-2.5">
                        <p className="font-semibold text-white text-sm">{proj.name}</p>
                        <span className={`text-[9px] px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider font-mono ${
                          proj.status === 'ACTIVE'
                            ? 'bg-emerald-950/40 border border-emerald-900/30 text-emerald-400'
                            : 'bg-slate-800 border border-slate-700 text-slate-400'
                        }`}>
                          {proj.status}
                        </span>
                        <span className="text-[10px] px-2 py-0.5 bg-slate-800 border border-slate-700 text-slate-300 rounded font-mono font-medium lowercase">
                          {proj.disaster_type}
                        </span>
                      </div>
                      <p className="text-xs text-slate-400 mt-1 line-clamp-1">
                        {proj.description || 'No description provided.'}
                      </p>
                    </div>
                    <Link
                      to={`/projects/${proj.id}`}
                      className="flex items-center space-x-1 text-xs font-semibold text-blue-400 hover:text-blue-300"
                    >
                      <span>Open Workspace</span>
                      <ChevronRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Members Section */}
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-lg font-bold text-white flex items-center space-x-2">
                <Users className="h-5 w-5 text-purple-500" />
                <span>Organization Members ({members.length})</span>
              </h4>
              <button
                onClick={() => setIsMemberModalOpen(true)}
                className="flex items-center space-x-1.5 bg-blue-600/10 hover:bg-blue-600/25 border border-blue-500/20 text-blue-400 text-xs px-2.5 py-1.5 rounded font-semibold transition-all"
              >
                <UserPlus className="h-3.5 w-3.5" />
                <span>Invite User</span>
              </button>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-900 text-slate-400 font-bold uppercase tracking-wider">
                    <th className="py-3 px-4">Name</th>
                    <th className="py-3 px-4">Email</th>
                    <th className="py-3 px-4 text-center">Role</th>
                    <th className="py-3 px-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-900/60 text-slate-300">
                  {members.map((m) => (
                    <tr key={m.user_id} className="hover:bg-slate-900/20 transition-colors">
                      <td className="py-3 px-4 font-semibold text-white">{m.name}</td>
                      <td className="py-3 px-4 font-mono">{m.email}</td>
                      <td className="py-3 px-4 text-center">
                        <button
                          onClick={() => handleUpdateMemberRole(m.user_id, m.role)}
                          className="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 rounded font-mono font-bold tracking-wider uppercase text-[10px]"
                        >
                          {m.role}
                        </button>
                      </td>
                      <td className="py-3 px-4 text-right">
                        <button
                          onClick={() => handleRemoveMember(m.user_id)}
                          className="text-red-400 hover:text-red-300 p-1.5 rounded hover:bg-red-500/10 transition-all"
                          title="Remove Member"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      {/* Project Modal */}
      {isProjectModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-md p-6 shadow-2xl">
            <h3 className="text-lg font-bold text-white mb-4">Create Project</h3>
            {projError && (
              <div className="mb-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded flex items-center space-x-2">
                <AlertCircle className="h-4 w-4" />
                <span>{projError}</span>
              </div>
            )}
            <form onSubmit={handleCreateProject} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Project Name
                </label>
                <input
                  type="text"
                  required
                  value={projName}
                  onChange={(e) => setProjName(e.target.value)}
                  placeholder="e.g. FloodShield"
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Disaster Type
                </label>
                <select
                  value={disasterType}
                  onChange={(e) => setDisasterType(e.target.value)}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none"
                >
                  <option value="flood">Flood Response</option>
                  <option value="earthquake">Earthquake Response</option>
                  <option value="landslide">Landslide Response</option>
                  <option value="cyclone">Cyclone Response</option>
                  <option value="wildfire">Wildfire Response</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Description
                </label>
                <textarea
                  value={projDesc}
                  onChange={(e) => setProjDesc(e.target.value)}
                  placeholder="Describe the scope, geofences, and target goals..."
                  rows={3}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none resize-none"
                />
              </div>
              <div className="flex items-center justify-end space-x-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsProjectModalOpen(false)}
                  className="text-xs font-semibold text-slate-400 hover:text-slate-200 px-3 py-2"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs px-4 py-2 rounded font-semibold transition-colors"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Member Modal */}
      {isMemberModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-md p-6 shadow-2xl">
            <h3 className="text-lg font-bold text-white mb-4">Invite Organization Member</h3>
            {memberError && (
              <div className="mb-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded flex items-center space-x-2">
                <AlertCircle className="h-4 w-4" />
                <span>{memberError}</span>
              </div>
            )}
            <form onSubmit={handleAddMember} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  User UUID (Sprint 1 Mock Add)
                </label>
                <input
                  type="text"
                  required
                  value={memberUserId}
                  onChange={(e) => setMemberUserId(e.target.value)}
                  placeholder="Enter user UUID to add directly"
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Role
                </label>
                <select
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value)}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none"
                >
                  <option value="MEMBER">Member (Read & Write)</option>
                  <option value="ADMIN">Admin (Full Control)</option>
                  <option value="OWNER">Owner (Organization Owner)</option>
                </select>
              </div>
              <div className="flex items-center justify-end space-x-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsMemberModalOpen(false)}
                  className="text-xs font-semibold text-slate-400 hover:text-slate-200 px-3 py-2"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs px-4 py-2 rounded font-semibold transition-colors"
                >
                  Add
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

// =====================================================================
// VIEW: PROJECT WORKSPACE
// =====================================================================

type ProjectTabType =
  | 'overview'
  | 'requirements'
  | 'architecture'
  | 'applications'
  | 'planning'
  | 'agents'
  | 'members'
  | 'documentation'
  | 'testing';

function ProjectWorkspaceView() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [org, setOrg] = useState<OrganizationResponse | null>(null);
  const [members, setMembers] = useState<ProjectMemberResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<ProjectTabType>('overview');

  // Archive & Edit Project State
  const [isArchiving, setIsArchiving] = useState(false);

  // Members Management State
  const [isMemberModalOpen, setIsMemberModalOpen] = useState(false);
  const [memberUserId, setMemberUserId] = useState('');
  const [memberRole, setMemberRole] = useState('DEVELOPER');
  const [memberError, setMemberError] = useState('');

  const loadData = async () => {
    if (!projectId) return;
    try {
      const details = await apiService.getProject(projectId);
      setProject(details);

      const parentOrg = await apiService.getOrganization(details.organization_id);
      setOrg(parentOrg);

      const mems = await apiService.listProjectMembers(projectId);
      setMembers(mems);
    } catch (err) {
      console.error(err);
      navigate('/dashboard');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [projectId]);

  const handleArchive = async () => {
    if (!projectId) return;
    if (!confirm('Are you sure you want to archive this project? This will freeze scaffolding engines.')) return;
    setIsArchiving(true);
    try {
      const updated = await apiService.archiveProject(projectId);
      setProject(updated);
      alert('Project archived.');
    } catch (err: any) {
      alert(err.message || 'Failed to archive project');
    } finally {
      setIsArchiving(false);
    }
  };

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    setMemberError('');
    if (!projectId || !memberUserId.trim()) return;

    try {
      await apiService.addProjectMember(projectId, memberUserId.trim(), memberRole);
      setMemberUserId('');
      setIsMemberModalOpen(false);
      loadData();
    } catch (err: any) {
      setMemberError(err.message || 'Failed to add member');
    }
  };

  const handleRemoveMember = async (userId: string) => {
    if (!projectId) return;
    if (!confirm('Remove member from this project workspace?')) return;
    try {
      await apiService.removeProjectMember(projectId, userId);
      loadData();
    } catch (err: any) {
      alert(err.message || 'Failed to remove project member');
    }
  };

  const handleUpdateMemberRole = async (userId: string, currentRole: string) => {
    if (!projectId) return;
    const roles: ('OWNER' | 'MANAGER' | 'DEVELOPER' | 'RESEARCHER' | 'REVIEWER')[] = ['OWNER', 'MANAGER', 'DEVELOPER', 'RESEARCHER', 'REVIEWER'];
    const nextRole = roles[(roles.indexOf(currentRole as any) + 1) % roles.length];

    try {
      await apiService.updateProjectMember(projectId, userId, nextRole);
      loadData();
    } catch (err: any) {
      alert(err.message || 'Failed to update role');
    }
  };

  if (loading) {
    return <div className="py-16 text-center text-slate-500 font-mono text-sm">Loading project workspace...</div>;
  }

  if (!project || !org) return null;

  const tabItems = [
    { id: 'overview', name: 'Overview', icon: LayoutDashboard },
    { id: 'requirements', name: 'Requirements', icon: FileText },
    { id: 'architecture', name: 'Architecture', icon: Layers },
    { id: 'applications', name: 'Applications', icon: AppWindow },
    { id: 'planning', name: 'Planning', icon: CalendarCheck },
    { id: 'agents', name: 'AI Agents', icon: Cpu },
    { id: 'members', name: 'Members', icon: Users },
    { id: 'documentation', name: 'Documentation', icon: BookOpen },
    { id: 'testing', name: 'Testing', icon: ShieldCheck },
  ] as const;

  return (
    <div className="max-w-5xl space-y-6">
      {/* Breadcrumb / Status Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between border-b border-slate-900 pb-6 gap-4">
        <div>
          <div className="flex items-center space-x-2 text-xs text-slate-400">
            <Link to="/organizations" className="hover:underline">Organizations</Link>
            <ChevronRight className="h-3 w-3" />
            <Link to={`/organizations/${org.id}`} className="hover:underline">{org.name}</Link>
            <ChevronRight className="h-3 w-3" />
            <span className="text-slate-200 font-medium">{project.name}</span>
          </div>
          <div className="flex items-center space-x-3 mt-2">
            <h2 className="text-2xl font-bold text-white">{project.name}</h2>
            <span className={`text-[10px] px-2 py-0.5 rounded font-bold font-mono border ${
              project.status === 'ACTIVE'
                ? 'bg-emerald-950/40 border-emerald-900/30 text-emerald-400'
                : 'bg-slate-800 border-slate-700 text-slate-400'
            }`}>
              {project.status}
            </span>
            <span className="text-xs px-2 py-0.5 bg-slate-800 border border-slate-700 text-slate-300 rounded font-mono font-medium">
              type: {project.disaster_type}
            </span>
          </div>
        </div>

        {project.status === 'ACTIVE' && (
          <button
            onClick={handleArchive}
            disabled={isArchiving}
            className="flex items-center space-x-1.5 self-start md:self-center border border-red-900/40 bg-red-950/10 hover:bg-red-950/30 text-red-400 px-3 py-1.5 rounded text-xs font-semibold transition-colors"
          >
            <Archive className="h-3.5 w-3.5" />
            <span>{isArchiving ? 'Archiving...' : 'Archive Project'}</span>
          </button>
        )}
      </div>

      {/* Tabs Switcher */}
      <div className="flex flex-wrap border-b border-[#1e293b] gap-1">
        {tabItems.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center space-x-2 px-4 py-3 text-xs font-semibold border-b-2 transition-all ${
                isActive
                  ? 'border-blue-500 text-white bg-blue-500/5'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.name}</span>
            </button>
          );
        })}
      </div>

      {/* Active Tab View */}
      <div className="py-4">
        {activeTab === 'overview' && (
          <div className="space-y-6">
            <div className="bg-slate-900/30 border border-slate-800 p-6 rounded-xl">
              <h3 className="text-base font-bold text-white">Project Description</h3>
              <p className="text-slate-300 text-sm mt-2 leading-relaxed">
                {project.description || 'No description provided for this project.'}
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
                <h4 className="text-sm font-bold text-slate-400 uppercase tracking-wider mb-4 flex items-center space-x-2">
                  <ShieldCheck className="h-4 w-4 text-emerald-500" />
                  <span>Research Status</span>
                </h4>
                <div className="space-y-2 text-xs font-mono text-slate-300">
                  <p>Target App: <span className="text-blue-400">FloodShield POC</span></p>
                  <p>Scaffolding Layer: <span className="text-blue-400">FastAPI backend + Vite React</span></p>
                  <p>Parent Organization: <span className="text-blue-400">{org.name}</span></p>
                </div>
              </div>
              <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
                <h4 className="text-sm font-bold text-slate-400 uppercase tracking-wider mb-4 flex items-center space-x-2">
                  <Users className="h-4 w-4 text-purple-500" />
                  <span>Workspace Members</span>
                </h4>
                <p className="text-xs text-slate-300 mb-2">
                  Total developers authorized to edit schemas: <span className="text-white font-bold">{members.length}</span>
                </p>
                <button
                  onClick={() => setActiveTab('members')}
                  className="text-xs font-semibold text-blue-400 hover:underline"
                >
                  Manage project permissions &rarr;
                </button>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'requirements' && (
          <RequirementsWorkspace projectId={projectId!} />
        )}

        {activeTab === 'architecture' && (
          <ArchitectureWorkspace projectId={projectId!} />
        )}

        {activeTab === 'applications' && (
          <ApplicationWorkspace projectId={projectId!} />
        )}

        {activeTab === 'planning' && (
          <PlanningWorkspace projectId={projectId!} />
        )}

        {activeTab === 'agents' && (
          <div className="space-y-6 max-w-4xl">
            <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
              <h3 className="text-lg font-bold text-white mb-2 flex items-center space-x-2">
                <Cpu className="h-5 w-5 text-blue-500" />
                <span>Specialized AI Agent Interfaces</span>
              </h3>
              <p className="text-sm text-slate-400 leading-relaxed mb-6">
                DisasterForge organizes tasks using specialized AI roles. For Sprint 1, agent signatures and abstract classes are defined in the AI Engine but no LLM models are invoked.
              </p>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="p-4 bg-slate-900/40 border border-slate-800 rounded-lg">
                  <h5 className="font-semibold text-white text-sm">Requirement Analyst</h5>
                  <p className="text-xs text-slate-400 mt-1">Converts raw natural language descriptions into structured software requirement specifications.</p>
                </div>
                <div className="p-4 bg-slate-900/40 border border-slate-800 rounded-lg">
                  <h5 className="font-semibold text-white text-sm">Architecture Agent</h5>
                  <p className="text-xs text-slate-400 mt-1">Extracts system tables, attributes, schemas, and API endpoints from finalized requirements.</p>
                </div>
                <div className="p-4 bg-slate-900/40 border border-slate-800 rounded-lg">
                  <h5 className="font-semibold text-white text-sm">Project Planner</h5>
                  <p className="text-xs text-slate-400 mt-1">Deconstructs features into development tasks with priorities and dependency chains.</p>
                </div>
                <div className="p-4 bg-slate-900/40 border border-slate-800 rounded-lg">
                  <h5 className="font-semibold text-white text-sm">Code Scaffolder</h5>
                  <p className="text-xs text-slate-400 mt-1">Generates complete directory structures and source files mapping schemas to code.</p>
                </div>
                <div className="p-4 bg-slate-900/40 border border-slate-800 rounded-lg">
                  <h5 className="font-semibold text-white text-sm">Documentation Agent</h5>
                  <p className="text-xs text-slate-400 mt-1">Produces user guides, API spec catalogs, and readme references for generated outputs.</p>
                </div>
                <div className="p-4 bg-slate-900/40 border border-slate-800 rounded-lg">
                  <h5 className="font-semibold text-white text-sm">Testing & Review Agents</h5>
                  <p className="text-xs text-slate-400 mt-1">Drafts test scripts and scans scaffolding against syntax correctness and security constraints.</p>
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'documentation' && (
          <div className="max-w-2xl text-center py-16 bg-[#0c101f] border border-[#1e293b] rounded-xl">
            <BookOpen className="h-12 w-12 text-slate-500 mx-auto mb-4" />
            <h3 className="text-lg font-semibold text-white">No dynamic documentation generated</h3>
            <p className="text-sm text-slate-400 mt-2 max-w-sm mx-auto">
              Markdown guide synthesis and technical references for scaffolded projects will be implemented in later stages.
            </p>
          </div>
        )}

        {activeTab === 'testing' && (
          <div className="max-w-2xl text-center py-16 bg-[#0c101f] border border-[#1e293b] rounded-xl">
            <ShieldCheck className="h-12 w-12 text-slate-500 mx-auto mb-4" />
            <h3 className="text-lg font-semibold text-white">No generated tests</h3>
            <p className="text-sm text-slate-400 mt-2 max-w-sm mx-auto">
              Automated test generation and codebase inspection gates will be introduced in subsequent sprints.
            </p>
          </div>
        )}

        {activeTab === 'members' && (
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-sm font-bold text-white flex items-center space-x-2 uppercase tracking-wider">
                <Users className="h-4 w-4 text-purple-500" />
                <span>Project Workspace Members ({members.length})</span>
              </h4>
              <button
                onClick={() => setIsMemberModalOpen(true)}
                className="flex items-center space-x-1.5 bg-blue-600/10 hover:bg-blue-600/25 border border-blue-500/20 text-blue-400 text-xs px-2.5 py-1.5 rounded font-semibold transition-all"
              >
                <UserPlus className="h-3.5 w-3.5" />
                <span>Grant Permission</span>
              </button>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-900 text-slate-400 font-bold uppercase tracking-wider">
                    <th className="py-3 px-4">Name</th>
                    <th className="py-3 px-4">Email</th>
                    <th className="py-3 px-4 text-center">Project Role</th>
                    <th className="py-3 px-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-900/60 text-slate-300">
                  {members.map((m) => (
                    <tr key={m.user_id} className="hover:bg-slate-900/20 transition-colors">
                      <td className="py-3 px-4 font-semibold text-white">{m.name}</td>
                      <td className="py-3 px-4 font-mono">{m.email}</td>
                      <td className="py-3 px-4 text-center">
                        <button
                          onClick={() => handleUpdateMemberRole(m.user_id, m.role)}
                          className="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 rounded font-mono font-bold uppercase text-[9px]"
                        >
                          {m.role}
                        </button>
                      </td>
                      <td className="py-3 px-4 text-right">
                        <button
                          onClick={() => handleRemoveMember(m.user_id)}
                          className="text-red-400 hover:text-red-300 p-1.5 rounded hover:bg-red-500/10 transition-all"
                          title="Revoke Permission"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* Add Project Member Modal */}
      {isMemberModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-md p-6 shadow-2xl">
            <h3 className="text-lg font-bold text-white mb-2">Grant Workspace Permission</h3>
            <p className="text-xs text-slate-400 mb-4">
              Authorized developers must already belong to the parent organization <strong>{org.name}</strong>.
            </p>
            {memberError && (
              <div className="mb-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded flex items-center space-x-2">
                <AlertCircle className="h-4 w-4" />
                <span>{memberError}</span>
              </div>
            )}
            <form onSubmit={handleAddMember} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  User UUID (Must belong to Org)
                </label>
                <input
                  type="text"
                  required
                  value={memberUserId}
                  onChange={(e) => setMemberUserId(e.target.value)}
                  placeholder="Enter User UUID"
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                  Role
                </label>
                <select
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value)}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-sm text-slate-200 outline-none"
                >
                  <option value="DEVELOPER">Developer (Read, Write & Compile)</option>
                  <option value="RESEARCHER">Researcher (Read & Inspect)</option>
                  <option value="REVIEWER">Reviewer (Approve PRDs & Schemas)</option>
                  <option value="MANAGER">Manager (Full Configuration)</option>
                  <option value="OWNER">Owner (Workspace Owner)</option>
                </select>
              </div>
              <div className="flex items-center justify-end space-x-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsMemberModalOpen(false)}
                  className="text-xs font-semibold text-slate-400 hover:text-slate-200 px-3 py-2"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs px-4 py-2 rounded font-semibold transition-colors"
                >
                  Add to project
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

// =====================================================================
// VIEW: REQUIREMENTS WORKSPACE (SPRINT 2)
// =====================================================================

interface RequirementsWorkspaceProps {
  projectId: string;
}

function RequirementsWorkspace({ projectId }: RequirementsWorkspaceProps) {
  const [activeSubTab, setActiveSubTab] = useState<'review' | 'actors' | 'usecases' | 'stories' | 'traceability' | 'history'>('review');
  const [requirements, setRequirements] = useState<RequirementResponse[]>([]);
  const [generations, setGenerations] = useState<RequirementGenerationResponse[]>([]);
  const [actors, setActors] = useState<ProjectActorResponse[]>([]);
  const [useCases, setUseCases] = useState<UseCaseResponse[]>([]);
  const [userStories, setUserStories] = useState<UserStoryResponse[]>([]);

  // Loading states
  const [loading, setLoading] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [error, setError] = useState('');

  // Filters
  const [filterType, setFilterType] = useState<string>('ALL');
  const [filterStatus, setFilterStatus] = useState<string>('ALL');
  const [filterPriority, setFilterPriority] = useState<string>('ALL');

  // Manual Creation Form
  const [isManualModalOpen, setIsManualModalOpen] = useState(false);
  const [manualCode, setManualCode] = useState('');
  const [manualTitle, setManualTitle] = useState('');
  const [manualDesc, setManualDesc] = useState('');
  const [manualType, setManualType] = useState('FUNCTIONAL');
  const [manualPriority, setManualPriority] = useState('MEDIUM');

  // Editing State
  const [editingReq, setEditingReq] = useState<RequirementResponse | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [editType, setEditType] = useState<'FUNCTIONAL' | 'NON_FUNCTIONAL' | 'CONSTRAINT'>('FUNCTIONAL');
  const [editPriority, setEditPriority] = useState<'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'>('LOW');

  // Details View Modal
  const [selectedReq, setSelectedReq] = useState<RequirementResponse | null>(null);

  const loadData = async () => {
    setLoading(true);
    setError('');
    try {
      const typeParam = filterType !== 'ALL' ? filterType : undefined;
      const statusParam = filterStatus !== 'ALL' ? filterStatus : undefined;
      const priorityParam = filterPriority !== 'ALL' ? filterPriority : undefined;

      const reqs = await apiService.listRequirements(projectId, {
        type: typeParam,
        status: statusParam,
        priority: priorityParam
      });
      setRequirements(reqs);

      const gens = await apiService.listGenerations(projectId);
      setGenerations(gens);

      const acts = await apiService.listProjectActors(projectId);
      setActors(acts);

      const ucs = await apiService.listProjectUseCases(projectId);
      setUseCases(ucs);

      const stories = await apiService.listProjectUserStories(projectId);
      setUserStories(stories);
    } catch (err: any) {
      setError(err.message || 'Failed to load requirement artifacts.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [projectId, filterType, filterStatus, filterPriority]);

  const handleAnalyze = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim()) return;

    setAnalyzing(true);
    setError('');
    try {
      await apiService.analyzeRequirements(projectId, prompt);
      setPrompt('');
      await loadData();
      setActiveSubTab('review');
    } catch (err: any) {
      setError(err.message || 'AI Generation failed. Check server connection.');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleApprove = async (reqId: string) => {
    try {
      await apiService.approveRequirement(projectId, reqId);
      await loadData();
    } catch (err: any) {
      alert(err.message || 'Only workspace Owners, Managers, or Researchers can approve requirements.');
    }
  };

  const handleReject = async (reqId: string) => {
    try {
      await apiService.rejectRequirement(projectId, reqId);
      await loadData();
    } catch (err: any) {
      alert(err.message || 'Only workspace Owners, Managers, or Researchers can reject requirements.');
    }
  };

  const handleCreateManual = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualCode.trim() || !manualTitle.trim() || !manualDesc.trim()) return;

    try {
      await apiService.createRequirement(projectId, {
        requirement_code: manualCode.trim().toUpperCase(),
        title: manualTitle.trim(),
        description: manualDesc.trim(),
        requirement_type: manualType,
        priority: manualPriority
      });
      setManualCode('');
      setManualTitle('');
      setManualDesc('');
      setIsManualModalOpen(false);
      await loadData();
    } catch (err: any) {
      alert(err.message || 'Code collision or creation limits exceeded.');
    }
  };

  const handleStartEdit = (req: RequirementResponse) => {
    setEditingReq(req);
    setEditTitle(req.title);
    setEditDesc(req.description);
    setEditType(req.requirement_type);
    setEditPriority(req.priority);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingReq) return;

    try {
      await apiService.updateRequirement(projectId, editingReq.id, {
        title: editTitle.trim(),
        description: editDesc.trim(),
        requirement_type: editType,
        priority: editPriority
      });
      setEditingReq(null);
      await loadData();
    } catch (err: any) {
      alert(err.message || 'Failed to update requirement details.');
    }
  };

  return (
    <div className="space-y-6">
      {/* AI Analysis Form Panel */}
      <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl p-6 shadow-md">
        <h3 className="text-base font-bold text-white mb-2 flex items-center space-x-2">
          <Brain className="h-5 w-5 text-blue-500" />
          <span>AI requirement analyst coordinator</span>
        </h3>
        <p className="text-xs text-slate-400 mb-4 leading-relaxed">
          Provide high-level guidelines below. Our Requirement Analyst Agent (prompt v1.0, gemini-2.5-pro) will decompose the scope into draft functional, non-functional constraints, use cases, and acceptance-tested stories.
        </p>
        <form onSubmit={handleAnalyze} className="space-y-3">
          <textarea
            required
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={analyzing}
            placeholder="e.g. Gather core requirements for emergency SOS requests, citizen real-time location streaming, and dispatcher agency dashboard dispatches."
            className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none transition-colors"
          />
          <div className="flex items-center justify-between">
            <span className="text-[10px] text-slate-500 font-mono">
              Engine: <span className="text-blue-400">gemini-2.5-pro</span> | Prompt: <span className="text-blue-400">requirement-analyst-v1</span>
            </span>
            <button
              type="submit"
              disabled={analyzing || !prompt.trim()}
              className="bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs px-4 py-2 rounded font-semibold transition-all flex items-center space-x-1.5"
            >
              {analyzing ? (
                <>
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  <span>Analyzing requirements...</span>
                </>
              ) : (
                <>
                  <Brain className="h-3.5 w-3.5" />
                  <span>Analyze with AI</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>

      {error && (
        <div className="bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-4 rounded-lg flex items-center space-x-2 font-mono">
          <AlertCircle className="h-4 w-4" />
          <span>{error}</span>
        </div>
      )}

      {/* Sub-tabs workspace navigation */}
      <div className="flex border-b border-[#1e293b] gap-1 bg-[#070a13] p-1 rounded-lg">
        {[
          { id: 'review', name: 'Review Proposal', icon: FileText },
          { id: 'actors', name: 'Actors', icon: Users },
          { id: 'usecases', name: 'Use Cases', icon: Layers },
          { id: 'stories', name: 'User Stories', icon: CalendarCheck },
          { id: 'traceability', name: 'Traceability Matrix', icon: ShieldCheck },
          { id: 'history', name: 'AI Gen History', icon: History }
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeSubTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveSubTab(tab.id as any)}
              className={`flex items-center space-x-2 px-3.5 py-2 text-[11px] font-bold rounded transition-all ${
                isActive
                  ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.name}</span>
            </button>
          );
        })}
      </div>

      {/* Tab content view area */}
      <div className="py-2">
        {loading ? (
          <div className="py-12 text-center text-slate-500 font-mono text-xs">Syncing workspace artifacts...</div>
        ) : (
          <>
            {/* SUBTAB: REVIEW REQUIREMENTS */}
            {activeSubTab === 'review' && (
              <div className="space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-[#0c101f]/40 p-4 border border-[#1e293b] rounded-lg">
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      value={filterType}
                      onChange={(e) => setFilterType(e.target.value)}
                      className="bg-[#070a13] border border-[#1e293b] text-slate-300 px-2.5 py-1.5 rounded text-[11px] outline-none"
                    >
                      <option value="ALL">All Types</option>
                      <option value="FUNCTIONAL">Functional</option>
                      <option value="NON_FUNCTIONAL">Non-Functional</option>
                      <option value="CONSTRAINT">Constraint</option>
                    </select>

                    <select
                      value={filterStatus}
                      onChange={(e) => setFilterStatus(e.target.value)}
                      className="bg-[#070a13] border border-[#1e293b] text-slate-300 px-2.5 py-1.5 rounded text-[11px] outline-none"
                    >
                      <option value="ALL">All Statuses</option>
                      <option value="DRAFT">Draft</option>
                      <option value="APPROVED">Approved</option>
                      <option value="REJECTED">Rejected</option>
                    </select>

                    <select
                      value={filterPriority}
                      onChange={(e) => setFilterPriority(e.target.value)}
                      className="bg-[#070a13] border border-[#1e293b] text-slate-300 px-2.5 py-1.5 rounded text-[11px] outline-none"
                    >
                      <option value="ALL">All Priorities</option>
                      <option value="CRITICAL">Critical</option>
                      <option value="HIGH">High</option>
                      <option value="MEDIUM">Medium</option>
                      <option value="LOW">Low</option>
                    </select>
                  </div>

                  <button
                    onClick={() => setIsManualModalOpen(true)}
                    className="flex items-center space-x-1.5 bg-blue-600 hover:bg-blue-700 text-white text-xs px-3.5 py-1.5 rounded font-semibold transition-all self-end sm:self-center"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>Create Manually</span>
                  </button>
                </div>

                {requirements.length === 0 ? (
                  <div className="text-center py-16 bg-[#0c101f] border border-[#1e293b] rounded-xl">
                    <FileText className="h-10 w-10 text-slate-500 mx-auto mb-3" />
                    <p className="text-xs text-slate-400">Your project has no matching requirements yet.</p>
                    <div className="flex items-center justify-center space-x-3 mt-4">
                      <button
                        onClick={() => setIsManualModalOpen(true)}
                        className="text-xs text-blue-400 border border-blue-500/20 hover:bg-blue-600/10 px-3 py-1.5 rounded"
                      >
                        Create Manually
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="overflow-x-auto border border-[#1e293b] rounded-xl bg-[#0c101f]">
                    <table className="w-full text-left border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-slate-900 text-slate-400 font-bold uppercase tracking-wider bg-slate-900/10">
                          <th className="py-3 px-4">Code</th>
                          <th className="py-3 px-4">Title</th>
                          <th className="py-3 px-4">Type</th>
                          <th className="py-3 px-4">Priority</th>
                          <th className="py-3 px-4">Provenance</th>
                          <th className="py-3 px-4">Status</th>
                          <th className="py-3 px-4 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-900/60 text-slate-300">
                        {requirements.map((req) => (
                          <tr key={req.id} className="hover:bg-slate-900/20 transition-colors">
                            <td className="py-3 px-4 font-mono font-bold text-white">{req.requirement_code}</td>
                            <td className="py-3 px-4 truncate max-w-[180px]">
                              <button
                                onClick={() => setSelectedReq(req)}
                                className="font-semibold text-slate-200 hover:text-blue-400 text-left hover:underline"
                              >
                                {req.title}
                              </button>
                            </td>
                            <td className="py-3 px-4">
                              <span className="text-[10px] font-mono">{req.requirement_type}</span>
                            </td>
                            <td className="py-3 px-4">
                              <span className={`text-[10px] px-2 py-0.5 rounded border ${
                                req.priority === 'CRITICAL' ? 'bg-red-950/20 border-red-900/30 text-red-400 font-bold' :
                                req.priority === 'HIGH' ? 'bg-orange-950/20 border-orange-900/30 text-orange-400' :
                                req.priority === 'MEDIUM' ? 'bg-blue-950/20 border-blue-900/30 text-blue-400' :
                                'bg-slate-800 border-slate-700 text-slate-300'
                              }`}>
                                {req.priority}
                              </span>
                            </td>
                            <td className="py-3 px-4">
                              <span className="text-[10px] font-mono text-slate-400 uppercase">{req.source}</span>
                            </td>
                            <td className="py-3 px-4">
                              <span className={`text-[10px] font-bold px-2 py-0.5 rounded border uppercase ${
                                req.status === 'APPROVED' ? 'bg-emerald-950/30 border-emerald-900/20 text-emerald-400' :
                                req.status === 'REJECTED' ? 'bg-red-950/30 border-red-900/20 text-red-400' :
                                'bg-yellow-950/30 border-yellow-900/20 text-yellow-500'
                              }`}>
                                {req.status}
                              </span>
                            </td>
                            <td className="py-3 px-4 text-right flex items-center justify-end space-x-2">
                              <button
                                onClick={() => setSelectedReq(req)}
                                className="text-slate-400 hover:text-slate-200 p-1 rounded"
                                title="Inspect Details"
                              >
                                <Eye className="h-3.5 w-3.5" />
                              </button>
                              <button
                                onClick={() => handleStartEdit(req)}
                                className="text-slate-400 hover:text-slate-200 p-1 rounded"
                                title="Edit Requirement"
                              >
                                <Edit className="h-3.5 w-3.5" />
                              </button>
                              {req.status !== 'APPROVED' && (
                                <button
                                  onClick={() => handleApprove(req.id)}
                                  className="text-emerald-500 hover:text-emerald-400 p-1 rounded"
                                  title="Approve Requirement"
                                >
                                  <CheckCircle className="h-3.5 w-3.5" />
                                </button>
                              )}
                              {req.status !== 'REJECTED' && (
                                <button
                                  onClick={() => handleReject(req.id)}
                                  className="text-red-500 hover:text-red-400 p-1 rounded"
                                  title="Reject Requirement"
                                >
                                  <XCircle className="h-3.5 w-3.5" />
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* SUBTAB: ACTORS */}
            {activeSubTab === 'actors' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {actors.length === 0 ? (
                  <div className="col-span-2 text-center py-12 text-slate-500 text-xs">No project actors identified. Run AI analysis.</div>
                ) : (
                  actors.map((act) => (
                    <div key={act.id} className="p-4 bg-[#0c101f] border border-[#1e293b] rounded-lg">
                      <div className="flex items-center justify-between mb-2">
                        <h4 className="font-semibold text-white text-sm">{act.name}</h4>
                        <span className="text-[10px] bg-blue-950/40 border border-blue-900/30 text-blue-400 px-2 py-0.5 rounded font-mono">
                          {act.actor_type}
                        </span>
                      </div>
                      <p className="text-xs text-slate-400">{act.description}</p>
                    </div>
                  ))
                )}
              </div>
            )}

            {/* SUBTAB: USE CASES */}
            {activeSubTab === 'usecases' && (
              <div className="space-y-4">
                {useCases.length === 0 ? (
                  <div className="text-center py-12 text-slate-500 text-xs">No use cases generated yet. Run AI analysis.</div>
                ) : (
                  useCases.map((uc) => {
                    const matchedActor = actors.find(a => a.id === uc.actor_id);
                    return (
                      <div key={uc.id} className="p-4 bg-[#0c101f] border border-[#1e293b] rounded-lg space-y-3">
                        <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                          <div>
                            <span className="text-xs font-mono font-bold text-blue-400 mr-2">{uc.use_case_code}</span>
                            <span className="font-bold text-white text-xs">{uc.title}</span>
                          </div>
                          <span className="text-[10px] text-slate-400 uppercase font-mono">Priority: {uc.priority}</span>
                        </div>
                        <p className="text-xs text-slate-300 leading-relaxed">{uc.description}</p>
                        <div className="flex flex-wrap items-center gap-4 text-[10px] text-slate-500 pt-1">
                          {matchedActor && (
                            <span className="bg-slate-900 px-2 py-0.5 border border-slate-800 rounded">
                              Actor: <strong className="text-slate-300">{matchedActor.name}</strong>
                            </span>
                          )}
                          <span className="flex items-center gap-1">
                            Traces to:
                            {uc.requirements.map(r => (
                              <span key={r.id} className="bg-slate-900/60 border border-slate-800 text-slate-400 px-1 py-0.2 rounded font-mono text-[9px]">
                                {r.requirement_code}
                              </span>
                            ))}
                          </span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            )}

            {/* SUBTAB: USER STORIES */}
            {activeSubTab === 'stories' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {userStories.length === 0 ? (
                  <div className="col-span-2 text-center py-12 text-slate-500 text-xs">No user stories scaffolded yet.</div>
                ) : (
                  userStories.map((story) => (
                    <div key={story.id} className="p-5 bg-[#0c101f] border border-[#1e293b] rounded-xl flex flex-col justify-between space-y-4">
                      <div>
                        <div className="flex items-center justify-between border-b border-slate-950 pb-2 mb-3">
                          <span className="text-[10px] font-mono font-bold text-purple-400">{story.story_code}</span>
                          <span className="text-[9px] uppercase border border-slate-700 bg-slate-900 text-slate-300 px-1.5 py-0.2 rounded font-mono font-medium">
                            Priority: {story.priority}
                          </span>
                        </div>
                        <h4 className="font-bold text-white text-xs mb-2">{story.title}</h4>
                        <p className="text-xs text-slate-300 font-sans italic leading-relaxed">
                          "{story.story}"
                        </p>
                      </div>

                      {/* Criteria */}
                      {story.acceptance_criteria.length > 0 && (
                        <div className="border-t border-slate-900 pt-3">
                          <p className="text-[9px] font-bold text-slate-500 uppercase tracking-wider mb-2">Acceptance Criteria</p>
                          <ul className="space-y-1.5">
                            {story.acceptance_criteria.map((ac) => (
                              <li key={ac.id} className="text-[10.5px] text-slate-400 font-mono leading-relaxed bg-[#070a13] p-1.5 border border-slate-900 rounded">
                                {ac.criterion}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {/* SUBTAB: TRACEABILITY TREE VIEW */}
            {activeSubTab === 'traceability' && (
              <div className="space-y-4">
                {requirements.length === 0 ? (
                  <div className="text-center py-12 text-slate-500 text-xs">No requirements found to map. Run AI analysis.</div>
                ) : (
                  requirements.map((req) => {
                    const linkedStories = userStories.filter(us => us.requirement_id === req.id);
                    const linkedUseCases = useCases.filter(uc => uc.requirements.some(r => r.id === req.id));
                    return (
                      <div key={req.id} className="p-4 bg-[#0c101f] border border-[#1e293b] rounded-xl space-y-4 shadow-sm transition-all hover:border-[#2e3e56]">
                        {/* Requirement Header node */}
                        <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                          <div className="flex items-center space-x-2">
                            <span className="font-mono font-bold text-white text-xs bg-slate-900 px-2 py-0.5 border border-slate-800 rounded">{req.requirement_code}</span>
                            <span className="font-bold text-slate-200 text-xs">{req.title}</span>
                          </div>
                          <span className={`text-[9px] font-bold font-mono px-2 py-0.5 border rounded uppercase ${
                            req.status === 'APPROVED' ? 'bg-emerald-950/20 border-emerald-900/30 text-emerald-400' :
                            'bg-yellow-950/20 border-yellow-900/30 text-yellow-500'
                          }`}>{req.status}</span>
                        </div>

                        {/* Indented Tree content */}
                        <div className="pl-4 space-y-3">
                          {/* User Stories subtree */}
                          {linkedStories.length > 0 && (
                            <div className="border-l-2 border-slate-800 pl-4 space-y-2">
                              <p className="text-[9px] font-bold text-slate-500 uppercase tracking-widest flex items-center space-x-1">
                                <span>&rarr;</span>
                                <span>Derived User Stories</span>
                              </p>
                              {linkedStories.map((us) => (
                                <div key={us.id} className="space-y-1.5">
                                  <div className="text-xs font-semibold text-slate-300">
                                    <span className="font-mono text-purple-400 mr-2">{us.story_code}</span>
                                    <span>{us.title}</span>
                                  </div>
                                  <ul className="pl-6 space-y-1 text-[10.5px] text-slate-400 font-mono">
                                    {us.acceptance_criteria.map(ac => (
                                      <li key={ac.id} className="list-disc leading-tight">{ac.criterion}</li>
                                    ))}
                                  </ul>
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Use cases subtree */}
                          {linkedUseCases.length > 0 && (
                            <div className="border-l-2 border-slate-800 pl-4 space-y-2">
                              <p className="text-[9px] font-bold text-slate-500 uppercase tracking-widest flex items-center space-x-1">
                                <span>&rarr;</span>
                                <span>Related Use Cases</span>
                              </p>
                              {linkedUseCases.map((uc) => {
                                const actor = actors.find(a => a.id === uc.actor_id);
                                return (
                                  <div key={uc.id} className="text-xs">
                                    <span className="font-mono text-blue-400 mr-2">{uc.use_case_code}</span>
                                    <span className="text-slate-300 font-medium">{uc.title}</span>
                                    {actor && (
                                      <span className="text-[9px] text-slate-500 font-mono ml-2">
                                        (Actor: {actor.name} - {actor.actor_type})
                                      </span>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}

                          {linkedStories.length === 0 && linkedUseCases.length === 0 && (
                            <p className="text-[10px] text-slate-500 italic">No links generated for this requirement.</p>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            )}

            {/* SUBTAB: GENERATION HISTORY */}
            {activeSubTab === 'history' && (
              <div className="space-y-4">
                {generations.length === 0 ? (
                  <div className="text-center py-12 text-slate-500 text-xs">No generations run yet. Enter a description and analyze.</div>
                ) : (
                  generations.map((gen) => (
                    <div key={gen.id} className="p-4 bg-[#0c101f] border border-[#1e293b] rounded-xl flex flex-col justify-between space-y-3 shadow-sm">
                      <div className="flex items-center justify-between border-b border-slate-900 pb-2">
                        <div className="flex items-center space-x-3">
                          <span className="text-xs font-bold text-white">Generation Runs</span>
                          <span className={`text-[9px] font-bold font-mono px-2 py-0.5 rounded border uppercase ${
                            gen.status === 'GENERATED' ? 'bg-emerald-950/20 border-emerald-900/30 text-emerald-400' :
                            gen.status === 'FAILED' ? 'bg-red-950/20 border-red-900/30 text-red-400' :
                            'bg-blue-950/20 border-blue-900/30 text-blue-400'
                          }`}>{gen.status}</span>
                        </div>
                        <span className="text-[10px] text-slate-500 font-mono">
                          {new Date(gen.created_at).toLocaleString()}
                        </span>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-[10.5px] font-mono text-slate-400 py-1">
                        <p>Provider: <strong className="text-slate-200">{gen.model_provider}</strong></p>
                        <p>Model: <strong className="text-slate-200">{gen.model_name}</strong></p>
                        <p>Latency: <strong className="text-slate-200">{gen.latency_ms ? `${(gen.latency_ms / 1000).toFixed(2)}s` : 'N/A'}</strong></p>
                        <p>Tokens: <strong className="text-slate-200">{gen.total_tokens || 'N/A'}</strong></p>
                      </div>

                      <div className="bg-[#070a13] p-3 border border-slate-900 rounded font-mono text-[10.5px] text-slate-300 space-y-1">
                        <p className="text-slate-500 font-bold uppercase text-[9px] tracking-wider">Raw Input description context</p>
                        <p className="line-clamp-2">{gen.input_payload.user_request || 'N/A'}</p>
                      </div>

                      {gen.error_message && (
                        <div className="bg-red-950/10 p-3 border border-red-900/20 rounded font-mono text-[10.5px] text-red-400 space-y-1">
                          <p className="text-red-500/80 font-bold uppercase text-[9px] tracking-wider">Execution Error</p>
                          <p>{gen.error_message}</p>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}
          </>
        )}
      </div>

      {/* MODAL: MANUAL REQUIREMENT CREATION */}
      {isManualModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-lg p-6 shadow-2xl">
            <h3 className="text-base font-bold text-white mb-4">Create Requirement Manually</h3>
            <form onSubmit={handleCreateManual} className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Requirement Code</label>
                  <input
                    type="text"
                    required
                    value={manualCode}
                    onChange={(e) => setManualCode(e.target.value)}
                    placeholder="e.g. FR-001 or NFR-001"
                    className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Requirement Type</label>
                  <select
                    value={manualType}
                    onChange={(e) => setManualType(e.target.value)}
                    className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                  >
                    <option value="FUNCTIONAL">Functional</option>
                    <option value="NON_FUNCTIONAL">Non-Functional</option>
                    <option value="CONSTRAINT">Constraint</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Requirement Title</label>
                <input
                  type="text"
                  required
                  value={manualTitle}
                  onChange={(e) => setManualTitle(e.target.value)}
                  placeholder="e.g. Citizen Incident reporting form submission"
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                />
              </div>

              <div>
                <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Detailed Description</label>
                <textarea
                  required
                  rows={4}
                  value={manualDesc}
                  onChange={(e) => setManualDesc(e.target.value)}
                  placeholder="Provide complete, testable capabilities..."
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none resize-none"
                />
              </div>

              <div>
                <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Priority</label>
                <select
                  value={manualPriority}
                  onChange={(e) => setManualPriority(e.target.value)}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                >
                  <option value="LOW">Low</option>
                  <option value="MEDIUM">Medium</option>
                  <option value="HIGH">High</option>
                  <option value="CRITICAL">Critical</option>
                </select>
              </div>

              <div className="flex items-center justify-end space-x-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsManualModalOpen(false)}
                  className="text-xs font-semibold text-slate-400 hover:text-slate-200 px-3 py-2"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs px-4 py-2 rounded font-semibold transition-colors"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: EDIT REQUIREMENT DETAILS */}
      {editingReq && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-lg p-6 shadow-2xl">
            <h3 className="text-base font-bold text-white mb-2">Edit Requirement Details</h3>
            <p className="text-[10px] text-slate-400 mb-4 font-mono">
              Provenance will transition to refined mode ({editingReq.source === 'AI_GENERATED' ? 'AI_REFINED' : 'HUMAN_REFINED'}) on material changes.
            </p>
            <form onSubmit={handleSaveEdit} className="space-y-4">
              <div>
                <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Title</label>
                <input
                  type="text"
                  required
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                />
              </div>

              <div>
                <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Description</label>
                <textarea
                  required
                  rows={4}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none resize-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Type</label>
                  <select
                    value={editType}
                    onChange={(e) => setEditType(e.target.value as any)}
                    className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                  >
                    <option value="FUNCTIONAL">Functional</option>
                    <option value="NON_FUNCTIONAL">Non-Functional</option>
                    <option value="CONSTRAINT">Constraint</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">Priority</label>
                  <select
                    value={editPriority}
                    onChange={(e) => setEditPriority(e.target.value as any)}
                    className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded px-3 py-2 text-xs text-slate-200 outline-none"
                  >
                    <option value="LOW">Low</option>
                    <option value="MEDIUM">Medium</option>
                    <option value="HIGH">High</option>
                    <option value="CRITICAL">Critical</option>
                  </select>
                </div>
              </div>

              <div className="flex items-center justify-end space-x-3 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingReq(null)}
                  className="text-xs font-semibold text-slate-400 hover:text-slate-200 px-3 py-2"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs px-4 py-2 rounded font-semibold transition-colors"
                >
                  Save Changes
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: REQUIREMENT INSPECT DETAILS */}
      {selectedReq && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
          <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl w-full max-w-lg p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-900 pb-2">
              <div>
                <span className="font-mono font-bold text-white text-xs bg-slate-900 px-2 py-0.5 border border-slate-800 rounded mr-2">{selectedReq.requirement_code}</span>
                <span className="font-bold text-slate-200 text-xs">{selectedReq.title}</span>
              </div>
              <button
                onClick={() => setSelectedReq(null)}
                className="text-slate-500 hover:text-slate-300 text-xs px-1"
              >
                Close
              </button>
            </div>

            <div className="space-y-2 text-xs">
              <p className="text-slate-400 font-bold uppercase tracking-wider text-[9px]">Description</p>
              <p className="text-slate-200 bg-[#070a13] p-3 border border-slate-900 rounded leading-relaxed">{selectedReq.description}</p>
            </div>

            <div className="grid grid-cols-2 gap-4 text-xs">
              <div className="space-y-1">
                <p className="text-slate-400 font-bold uppercase tracking-wider text-[9px]">Requirement Type</p>
                <p className="text-slate-200 font-semibold">{selectedReq.requirement_type}</p>
              </div>
              <div className="space-y-1">
                <p className="text-slate-400 font-bold uppercase tracking-wider text-[9px]">Priority</p>
                <p className="text-slate-200 font-semibold">{selectedReq.priority}</p>
              </div>
              <div className="space-y-1">
                <p className="text-slate-400 font-bold uppercase tracking-wider text-[9px]">Current Status</p>
                <p className="text-slate-200 font-semibold uppercase">{selectedReq.status}</p>
              </div>
              <div className="space-y-1">
                <p className="text-slate-400 font-bold uppercase tracking-wider text-[9px]">Confidence</p>
                <p className="text-slate-200 font-semibold">{selectedReq.confidence !== null ? `${(selectedReq.confidence * 100).toFixed(0)}%` : 'N/A'}</p>
              </div>
              <div className="space-y-1">
                <p className="text-slate-400 font-bold uppercase tracking-wider text-[9px]">Provenance Source</p>
                <p className="text-slate-200 font-semibold font-mono text-[10px] uppercase">{selectedReq.source}</p>
              </div>
              <div className="space-y-1 col-span-2 border-t border-slate-900 pt-2">
                <p className="text-slate-500 font-bold uppercase tracking-wider text-[8px]">Audit logs info</p>
                <p className="text-[10px] text-slate-400">Created: {new Date(selectedReq.created_at).toLocaleString()}</p>
                {selectedReq.approved_at && (
                  <p className="text-[10px] text-emerald-400">Approved: {new Date(selectedReq.approved_at).toLocaleString()} by {selectedReq.approved_by}</p>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// =====================================================================
// VIEW: LOGIN
// =====================================================================

function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      const resp = await apiService.login(email, password);
      await login(resp.access_token);
      navigate('/dashboard');
    } catch (err: any) {
      setError(err.message || 'Login failed. Please check credentials.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#070a13] flex items-center justify-center p-4">
      {/* Box */}
      <div className="w-full max-w-md bg-[#0c101f] border border-[#1e293b]/70 rounded-2xl p-8 shadow-2xl space-y-6">
        <div className="text-center space-y-2">
          <div className="inline-flex p-3 bg-blue-600/10 text-blue-500 rounded-xl border border-blue-500/20 mb-2">
            <Terminal className="h-8 w-8" />
          </div>
          <h2 className="text-2xl font-extrabold text-white tracking-wide">Welcome to DisasterForge</h2>
          <p className="text-xs text-slate-400">AI-assisted engineering for crisis response systems</p>
        </div>

        {error && (
          <div className="bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3.5 rounded-lg flex items-center space-x-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
              Email Address
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@agency.gov"
              className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded-lg px-4 py-2.5 text-sm text-slate-200 outline-none transition-colors"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
              Password
            </label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="â€¢â€¢â€¢â€¢â€¢â€¢â€¢â€¢"
              className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded-lg px-4 py-2.5 text-sm text-slate-200 outline-none transition-colors"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white py-2.5 rounded-lg text-sm font-semibold transition-colors flex items-center justify-center space-x-2"
          >
            {submitting ? (
              <RefreshCw className="h-4 w-4 animate-spin" />
            ) : (
              <>
                <Lock className="h-4 w-4" />
                <span>Log In</span>
              </>
            )}
          </button>
        </form>

        <div className="text-center pt-2">
          <p className="text-xs text-slate-400">
            Don't have an account?{' '}
            <Link to="/register" className="text-blue-400 hover:underline">
              Create an account
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}

// =====================================================================
// VIEW: REGISTER
// =====================================================================

function RegisterPage() {
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      await apiService.register(name, email, password);
      alert('Registration successful! Please login.');
      navigate('/login');
    } catch (err: any) {
      setError(err.message || 'Registration failed. Try again.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#070a13] flex items-center justify-center p-4">
      {/* Box */}
      <div className="w-full max-w-md bg-[#0c101f] border border-[#1e293b]/70 rounded-2xl p-8 shadow-2xl space-y-6">
        <div className="text-center space-y-2">
          <div className="inline-flex p-3 bg-blue-600/10 text-blue-500 rounded-xl border border-blue-500/20 mb-2">
            <Terminal className="h-8 w-8" />
          </div>
          <h2 className="text-2xl font-extrabold text-white tracking-wide">Create Account</h2>
          <p className="text-xs text-slate-400">Join the DisasterForge team workspace</p>
        </div>

        {error && (
          <div className="bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3.5 rounded-lg flex items-center space-x-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
              Full Name
            </label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Bishal Duarah"
              className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded-lg px-4 py-2.5 text-sm text-slate-200 outline-none transition-colors"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
              Email Address
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@agency.gov"
              className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded-lg px-4 py-2.5 text-sm text-slate-200 outline-none transition-colors"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-2">
              Password (Min 8 characters)
            </label>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="â€¢â€¢â€¢â€¢â€¢â€¢â€¢â€¢"
              className="w-full bg-[#070a13] border border-[#1e293b] focus:border-blue-500 rounded-lg px-4 py-2.5 text-sm text-slate-200 outline-none transition-colors"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white py-2.5 rounded-lg text-sm font-semibold transition-colors flex items-center justify-center space-x-2"
          >
            {submitting ? (
              <RefreshCw className="h-4 w-4 animate-spin" />
            ) : (
              <>
                <UserPlus className="h-4 w-4" />
                <span>Register</span>
              </>
            )}
          </button>
        </form>

        <div className="text-center pt-2">
          <p className="text-xs text-slate-400">
            Already have an account?{' '}
            <Link to="/login" className="text-blue-400 hover:underline">
              Log In
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}

// =====================================================================
// MAIN ROUTER COMPONENT
// =====================================================================

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<LandingRoute />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route
            path="/*"
            element={
              <ProtectedRoute>
                <AppLayout />
              </ProtectedRoute>
            }
          />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
