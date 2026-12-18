// A fictional applicant shaped like the real use case (Indian degrees, a UK MSc in progress). Not real data.
module.exports = {
  schema: 'phd-radar-profile/1', name: 'Test Applicant', nationality: 'IN', age: 31, current_country: 'GB',
  residence_history: [{ country: 'IN', from: '1995-01', to: '2026-09-23' }, { country: 'GB', from: '2026-09-24', to: null }],
  uk_fee_status: 'international',
  languages: [{ language: 'English', level: 'fluent' }, { language: 'Bengali', level: 'native' }],
  degrees: [
    { level: 'bachelor', subject: 'Political Science', institution: 'Indian University', country: 'IN', completed: true, grade_text: '55%', grade_percent: 55, uk_equivalent: null },
    { level: 'master', subject: 'Journalism', institution: 'Indian Institute', country: 'IN', completed: true, grade_text: '6.40/10 CGPA', grade_cgpa: 6.4, thesis: true, uk_equivalent: null },
    { level: 'master', subject: 'Computational and Data Journalism', institution: 'Cardiff University', country: 'GB', completed: false, expected_completion: '2027-09-30', interim_marks: [80, 80], research_methods: true, taught_in_english: true }
  ],
  subject_keywords: ['journalism', 'media', 'political science', 'data journalism', 'communication'],
  experience_years: 7, experience_areas: ['journalism', 'data journalism'], skills: ['python', 'scraping'],
  earliest_start: '2027-10-01',
  institution_evidence: [{ institution: 'Cardiff University', unit: 'School of Journalism, Media and Culture (JOMEC)', unit_keywords: ['journalism, media and culture', 'jomec'], rule: 'masters_supersedes_ug', evidence: 'Written confirmation (private)', date: '2026-10-01' }],
  equivalence_evidence: []
};
