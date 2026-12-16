"""Offline population experiments over Aurora's canonical virtual inheritance.

These sandbox selection weights describe an invented environment, never the
saved expression profiles, artwork, combat balance, or real DNA functionality.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import math
import random
from statistics import fmean
from typing import Any

from genetics.engine import _canonical, _individual_dict, breed, founders
from genetics.models import ALLELES, LOCI, Genotype, Individual, SpeciesConfig

LAB_VERSION = "aurora-dna-lab-v1"


def integer(value: Any, low: int, high: int, label: str) -> None:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer in {low}..{high}")


def finite(value: Any, low: float, high: float, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} must be finite in {low}..{high}")


@dataclass(frozen=True)
class LabConfig:
    seed: int = 20260920
    population: int = 48
    generations: int = 35
    locus: int = 8
    allele: int = 3
    selection: float = 0.8
    dominance: float = 0.5
    mutation: float = 0.001
    recombination: float = 0.12
    bottleneck_generation: int = 0
    bottleneck_size: int = 8
    bottleneck_duration: int = 3

    def __post_init__(self) -> None:
        integer(self.seed, 0, 2**53 - 1, "seed")
        integer(self.population, 8, 128, "population")
        integer(self.generations, 1, 80, "generations")
        integer(self.locus, 0, LOCI - 1, "locus")
        integer(self.allele, 0, ALLELES - 1, "allele")
        finite(self.selection, 0, 2, "selection")
        finite(self.dominance, 0, 1, "dominance")
        finite(self.mutation, 0, 0.05, "mutation")
        finite(self.recombination, 0, 0.5, "recombination")
        integer(self.bottleneck_generation, 0, self.generations, "bottleneck generation")
        integer(self.bottleneck_size, 2, self.population, "bottleneck size")
        integer(self.bottleneck_duration, 1, 10, "bottleneck duration")

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> LabConfig:
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__):
            raise ValueError("unsupported experiment fields")
        return cls(**value)


def allele_dose(individual: Individual, locus: int, allele: int) -> int:
    return sum(copy[locus] == allele for copy in individual.genotype.haplotypes)


def reproductive_weight(individual: Individual, config: LabConfig) -> float:
    """Weights w0=1, w1=1+h*s, w2=1+s, used only in this sandbox."""
    dose = allele_dose(individual, config.locus, config.allele)
    return 1 + config.selection * (config.dominance if dose == 1 else dose == 2)


def population_metrics(population: tuple[Individual, ...], config: LabConfig) -> dict[str, Any]:
    frequencies = [[sum(copy[locus] == allele for ind in population for copy in ind.genotype.haplotypes)
                    / (2 * len(population)) for allele in range(ALLELES)] for locus in range(LOCI)]
    return {
        "size": len(population),
        "target_frequency": frequencies[config.locus][config.allele],
        "observed_heterozygosity": fmean(a != b for ind in population for a, b in zip(*ind.genotype.haplotypes)),
        "expected_gene_diversity": fmean(1 - sum(p * p for p in values) for values in frequencies),
        "alleles_present": sum(p > 0 for values in frequencies for p in values),
        "mutations": sum(len(ind.mutations) for ind in population),
        "mean_reproductive_weight": fmean(reproductive_weight(ind, config) for ind in population),
        "frequencies": frequencies,
    }


def hypothetical_edit(individual: Individual, *, copy: int, locus: int, allele: int) -> tuple[Individual, dict[str, Any]]:
    """New sandbox identity only; never alters the source individual or its art."""
    integer(copy, 0, 1, "copy")
    integer(locus, 0, LOCI - 1, "locus")
    integer(allele, 0, ALLELES - 1, "allele")
    copies = [list(haplotype) for haplotype in individual.genotype.haplotypes]
    before = copies[copy][locus]
    copies[copy][locus] = allele
    genome = Genotype(copies)
    audit = {"source_id": individual.id, "copy": copy, "locus": locus, "before": before, "after": allele,
             "changed": before != allele, "source_genome_sha256": hashlib.sha256(individual.genotype.pack()).hexdigest(),
             "edited_genome_sha256": hashlib.sha256(genome.pack()).hexdigest(), "scope": "hypothetical_germline"}
    identifier = hashlib.sha256(_canonical([LAB_VERSION, "edit", audit])).hexdigest()[:24]
    # Existing mutation records belong to the source's inheritance event, not
    # this experimental edit. They remain available through audit.source_id.
    return replace(individual, id=identifier, genotype=genome, mutations=()), audit


def inheritance_probabilities(first: Genotype, second: Genotype, *, locus: int, allele: int) -> dict[str, float]:
    """Exact one-locus Mendelian probabilities; no mutation, linkage irrelevant."""
    integer(locus, 0, LOCI - 1, "locus")
    integer(allele, 0, ALLELES - 1, "allele")
    p = sum(copy[locus] == allele for copy in first.haplotypes) / 2
    q = sum(copy[locus] == allele for copy in second.haplotypes) / 2
    return {"parent_transmission": p, "mate_transmission": q, "offspring_zero_copies": (1-p)*(1-q),
            "offspring_one_copy": p*(1-q)+(1-p)*q, "offspring_two_copies": p*q,
            "offspring_allele_frequency": (p+q)/2}


def edit_preview(first: Individual, second: Individual, *, copy: int, locus: int, allele: int,
                 seed: int = 20260920, samples: int = 64, scope: str = "germline") -> dict[str, Any]:
    if first.id == second.id or first.species_id != second.species_id:
        raise ValueError("edit preview requires distinct source parents of the same species")
    integer(seed, 0, 2**53 - 1, "seed")
    integer(samples, 8, 256, "samples")
    if scope not in {"germline", "somatic"}:
        raise ValueError("scope must be germline or somatic")
    edited, audit = hypothetical_edit(first, copy=copy, locus=locus, allele=allele)
    inherited = edited if scope == "germline" else first
    species = SpeciesConfig(species_id=first.species_id, mutation_rate=0)
    rng = random.Random(seed)
    children = [breed(inherited, second, species=species, rng=rng, generation=max(first.generation, second.generation)+1,
                      index=index, namespace=f"{LAB_VERSION}:edit-preview:{seed}") for index in range(samples)]
    counts = [sum(allele_dose(ind, locus, allele) == dose for ind in children) for dose in range(3)]
    return {"audit": audit | {"scope": scope}, "edited": _individual_dict(edited),
            "before": inheritance_probabilities(first.genotype, second.genotype, locus=locus, allele=allele),
            "after": inheritance_probabilities(inherited.genotype, second.genotype, locus=locus, allele=allele),
            "sample_seed": seed, "sample_size": samples, "sample_copy_counts": counts,
            "sample_children": [_individual_dict(ind) for ind in children[:8]],
            "interpretation": "Idealized virtual edit. Somatic edits leave the inherited genotype unchanged. No repair, mosaicism, off-target biology, art, or combat effects are predicted."}


def simulate(config: LabConfig) -> dict[str, Any]:
    """Paired neutral/selection populations with same founders and seeded RNG.

    Ordered parents are sampled by weight without selfing; full population
    replacement occurs each generation. This is not exact Wright–Fisher.
    """
    species = SpeciesConfig(mutation_rate=config.mutation, crossover_rate=config.recombination)
    initial = founders(species, seed=config.seed, population_size=config.population)
    arms = []
    for name, strength in (("neutral", 0.0), ("selection", config.selection)):
        current_config = replace(config, selection=strength)
        rng = random.Random(config.seed ^ 0xA070FA)
        population = initial
        lineage = [_individual_dict(ind) for ind in population]
        history = []
        for generation in range(config.generations + 1):
            history.append({"generation": generation, **population_metrics(population, current_config),
                            "individual_ids": [ind.id for ind in population]})
            if generation == config.generations:
                break
            child_generation = generation + 1
            narrow = config.bottleneck_generation > 0 and config.bottleneck_generation <= child_generation < config.bottleneck_generation + config.bottleneck_duration
            size = config.bottleneck_size if narrow else config.population
            weights = [reproductive_weight(ind, current_config) for ind in population]
            children = []
            for index in range(size):
                first_index = rng.choices(range(len(population)), weights=weights, k=1)[0]
                other_indices = [i for i in range(len(population)) if i != first_index]
                second_index = rng.choices(other_indices, weights=[weights[i] for i in other_indices], k=1)[0]
                child = breed(population[first_index], population[second_index], species=species, rng=rng,
                              generation=child_generation, index=index, namespace=f"{LAB_VERSION}:{config.seed}:{name}")
                children.append(child)
            population = tuple(children)
            lineage.extend(_individual_dict(ind) for ind in population)
        # Drop redundant descriptor arrays to keep the standalone lab compact.
        for individual in lineage:
            individual.pop("variation")
        arms.append({"name": name, "history": history, "individuals": lineage})
    return {"lab_version": LAB_VERSION, "config": asdict(config), "arms": arms,
            "model": "Finite diploid population; non-overlapping generations; weighted distinct parents; no selfing; four independent linkage groups of eight virtual loci.",
            "fitness_policy": "Experiment-only relative reproductive weights 1, 1+h*s, 1+s. Unrelated to saved expression profiles, real DNA, artwork or battle stats."}


def life_history(*, age_days: int, training_xp: int, maturation_days: int = 28) -> dict[str, Any]:
    """Authored life-history thought experiment, not an inferred Lumifin trait.

    Age and accumulated XP belong to one individual. Maturation timing is a
    separate configurable predisposition; no existing allele determines it.
    The bounded smoothstep is a game-design curve, not a fitted growth model.
    """
    integer(age_days, 0, 10000, "age days")
    integer(training_xp, 0, 1000000, "training XP")
    integer(maturation_days, 1, 365, "maturation days")
    t = min(age_days / maturation_days, 1.0)
    maturity = t * t * (3 - 2 * t)
    level = max(1, max((n for n in range(1, 101) if n**3 <= training_xp), default=1))
    return {"age_days": age_days, "training_xp": training_xp, "maturation_days": maturation_days,
            "maturity": maturity, "life_stage": "hatchling" if t < 0.25 else "juvenile" if t < 1 else "mature",
            "training_level": level, "offspring_initial_age_days": 0, "offspring_initial_training_xp": 0,
            "interpretation": "Authored host scenario only. XP uses the medium-fast level-cubed thresholds; age has no combat effect. Maturation timing is not derived from the current genome or expression model. No senescence or mortality is simulated."}
