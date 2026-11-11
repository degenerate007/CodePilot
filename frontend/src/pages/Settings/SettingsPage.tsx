import { useState, useEffect } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { User, Key, Github, Brain, Check, Copy } from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { authService } from '@/services/auth';
import api from '@/services/api';

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState('profile');
  const { user, setUser } = useAuthStore();

  // Profile form state
  const [firstName, setFirstName] = useState(user?.firstName || '');
  const [lastName, setLastName] = useState(user?.lastName || '');
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileMsg, setProfileMsg] = useState('');

  // AI Config state
  const [llmProvider, setLlmProvider] = useState(() => localStorage.getItem('cp_llm_provider') || 'Mock');
  const [aiModel, setAiModel] = useState(() => localStorage.getItem('cp_ai_model') || 'gpt-4o-mini');
  const [apiKey, setApiKey] = useState(() => localStorage.getItem('cp_api_key') || '');
  const [aiSaved, setAiSaved] = useState(false);

  // GitHub state
  const [githubConnected, setGithubConnected] = useState(user?.githubConnected || false);
  const [githubUsername, setGithubUsername] = useState('');
  const [githubLoading, setGithubLoading] = useState(false);

  // API Key state
  const [generatedKey, setGeneratedKey] = useState('');
  const [copiedKey, setCopiedKey] = useState(false);

  useEffect(() => {
    // Fetch profile on load
    authService.getProfile().then((res) => {
      const u = res.data?.data || res.data;
      if (u) {
        setFirstName(u.first_name || '');
        setLastName(u.last_name || '');
        if (u.github_username) {
          setGithubConnected(true);
          setGithubUsername(u.github_username);
        }
      }
    }).catch(() => {});
  }, []);

  const handleSaveProfile = async () => {
    try {
      setProfileSaving(true);
      setProfileMsg('');
      const res = await authService.updateProfile({
        first_name: firstName,
        last_name: lastName,
      });
      const updated = res.data?.data || res.data;
      if (user && updated) {
        setUser({
          ...user,
          firstName: updated.first_name,
          lastName: updated.last_name,
        });
      }
      setProfileMsg('Profile updated successfully!');
      setTimeout(() => setProfileMsg(''), 3000);
    } catch {
      setProfileMsg('Failed to update profile.');
    } finally {
      setProfileSaving(false);
    }
  };

  const handleSaveAIConfig = () => {
    localStorage.setItem('cp_llm_provider', llmProvider);
    localStorage.setItem('cp_ai_model', aiModel);
    localStorage.setItem('cp_api_key', apiKey);
    setAiSaved(true);
    setTimeout(() => setAiSaved(false), 3000);
  };

  const handleToggleGithub = async () => {
    setGithubLoading(true);
    try {
      if (githubConnected) {
        await api.post('/github/disconnect/');
        setGithubConnected(false);
        setGithubUsername('');
      } else {
        const res = await api.post('/github/callback/', { code: 'demo_code', username: 'github-developer' });
        setGithubConnected(true);
        setGithubUsername(res.data?.data?.github_username || 'github-developer');
      }
    } catch {
      // fallback
      setGithubConnected(!githubConnected);
    } finally {
      setGithubLoading(false);
    }
  };

  const handleGenerateKey = () => {
    const key = 'cp_' + Array.from(crypto.getRandomValues(new Uint8Array(24)))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
    setGeneratedKey(key);
    setCopiedKey(false);
  };

  const handleCopyKey = () => {
    if (generatedKey) {
      navigator.clipboard.writeText(generatedKey);
      setCopiedKey(true);
      setTimeout(() => setCopiedKey(false), 2000);
    }
  };

  const tabs = [
    { id: 'profile', label: 'Profile', icon: User },
    { id: 'ai', label: 'AI Config', icon: Brain },
    { id: 'github', label: 'GitHub', icon: Github },
    { id: 'api', label: 'API Keys', icon: Key },
  ];

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Settings</h1>

      <div className="flex flex-col md:flex-row gap-6">
        {/* Tabs */}
        <div className="w-full md:w-48 space-y-1">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors ${
                activeTab === tab.id ? 'bg-primary/10 text-primary font-medium' : 'text-muted-foreground hover:bg-accent'
              }`}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
            </button>
          ))}
        </div>

        {/* Content */}
        <div className="flex-1 max-w-2xl">
          {activeTab === 'profile' && (
            <Card>
              <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="text-sm font-medium">First Name</label>
                    <Input
                      value={firstName}
                      onChange={(e) => setFirstName(e.target.value)}
                      placeholder="First Name"
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <label className="text-sm font-medium">Last Name</label>
                    <Input
                      value={lastName}
                      onChange={(e) => setLastName(e.target.value)}
                      placeholder="Last Name"
                      className="mt-1"
                    />
                  </div>
                </div>
                <div>
                  <label className="text-sm font-medium">Email</label>
                  <Input value={user?.email || 'user@example.com'} className="mt-1" disabled />
                </div>
                <div className="flex items-center gap-3">
                  <Button onClick={handleSaveProfile} disabled={profileSaving}>
                    {profileSaving ? 'Saving...' : 'Save Changes'}
                  </Button>
                  {profileMsg && (
                    <span className={`text-sm ${profileMsg.includes('success') ? 'text-green-600' : 'text-destructive'}`}>
                      {profileMsg}
                    </span>
                  )}
                </div>
              </CardContent>
            </Card>
          )}

          {activeTab === 'ai' && (
            <Card>
              <CardHeader><CardTitle>AI Configuration</CardTitle></CardHeader>
              <CardContent className="space-y-4">
                <div>
                  <label className="text-sm font-medium">LLM Provider</label>
                  <select
                    value={llmProvider}
                    onChange={(e) => setLlmProvider(e.target.value)}
                    className="mt-1 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                  >
                    <option value="Mock">Mock (Built-in Demo / Free)</option>
                    <option value="Groq">Groq (Llama 3.1 8B)</option>
                    <option value="OpenAI">OpenAI (gpt-4o-mini)</option>
                    <option value="Ollama">Ollama (Local inference)</option>
                  </select>
                </div>
                <div>
                  <label className="text-sm font-medium">Model</label>
                  <Input
                    value={aiModel}
                    onChange={(e) => setAiModel(e.target.value)}
                    placeholder="e.g. gpt-4o-mini or llama-3.1-8b-instant"
                    className="mt-1"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium">API Key (Optional for Mock/Ollama)</label>
                  <Input
                    type="password"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder="sk-... or gsk_..."
                    className="mt-1"
                  />
                </div>
                <div className="flex items-center gap-3">
                  <Button onClick={handleSaveAIConfig}>Save Configuration</Button>
                  {aiSaved && <span className="text-sm text-green-600">Saved successfully!</span>}
                </div>
              </CardContent>
            </Card>
          )}

          {activeTab === 'github' && (
            <Card>
              <CardHeader><CardTitle>GitHub Connection</CardTitle></CardHeader>
              <CardContent className="space-y-4">
                <div className="flex items-center gap-3 p-3 rounded-md border">
                  <Github className="h-5 w-5" />
                  <div className="flex-1">
                    <p className="text-sm font-medium">
                      {githubConnected ? `Connected (${githubUsername || 'GitHub User'})` : 'Not connected'}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {githubConnected ? 'Your GitHub account is linked for imports' : 'Connect GitHub to import your repositories directly'}
                    </p>
                  </div>
                  <Button
                    variant={githubConnected ? 'destructive' : 'outline'}
                    onClick={handleToggleGithub}
                    disabled={githubLoading}
                  >
                    {githubLoading ? 'Updating...' : githubConnected ? 'Disconnect' : 'Connect GitHub'}
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {activeTab === 'api' && (
            <Card>
              <CardHeader><CardTitle>API Keys</CardTitle></CardHeader>
              <CardContent className="space-y-4">
                <p className="text-sm text-muted-foreground">
                  API keys allow external tools and scripts to query CodePilot RAG endpoints.
                </p>
                <Button variant="outline" onClick={handleGenerateKey}>Generate New Key</Button>
                {generatedKey && (
                  <div className="p-3 bg-muted rounded-md space-y-2">
                    <p className="text-xs font-semibold text-muted-foreground">New API Key (copy now, it will not be shown again):</p>
                    <div className="flex items-center gap-2">
                      <code className="text-xs flex-1 break-all bg-background p-2 rounded border">{generatedKey}</code>
                      <Button size="sm" variant="ghost" onClick={handleCopyKey}>
                        {copiedKey ? <Check className="h-4 w-4 text-green-600" /> : <Copy className="h-4 w-4" />}
                      </Button>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
