"""
AI domain fixtures for Marcus testing.

Provides real AI-related objects for testing AI components,
analysis engines, and enrichment systems without external API calls.
"""

import pytest

from src.ai.providers.base_provider import EffortEstimate, SemanticAnalysis


@pytest.fixture
def sample_semantic_analysis():
    """Create a real semantic analysis result for testing."""
    return SemanticAnalysis(
        complexity_score=0.75,
        technical_keywords=["authentication", "oauth", "security", "jwt", "hash"],
        domain_area="backend",
        estimated_effort=8.0,
        confidence=0.85,
        key_concepts=["user management", "security", "authentication flow"],
        dependencies=["database", "encryption library"],
        risks=["security vulnerabilities", "oauth configuration complexity"],
    )


@pytest.fixture
def sample_effort_estimate():
    """Create a real effort estimate for testing."""
    return EffortEstimate(
        total_hours=12.5,
        confidence_level=0.8,
        breakdown={
            "design": 2.0,
            "implementation": 8.0,
            "testing": 1.5,
            "documentation": 1.0,
        },
        complexity_factors=["oauth integration", "security requirements"],
        assumptions=["existing user model", "standard authentication flow"],
    )


@pytest.fixture
def ai_analysis_context():
    """Create context for AI analysis operations."""
    return {
        "project_domain": "web_development",
        "technical_stack": ["python", "javascript", "postgresql"],
        "team_expertise": ["backend", "frontend", "databases"],
        "project_complexity": "medium",
        "current_phase": "implementation",
        "available_resources": ["development team", "staging environment"],
        "constraints": ["2-week deadline", "security requirements"],
    }
