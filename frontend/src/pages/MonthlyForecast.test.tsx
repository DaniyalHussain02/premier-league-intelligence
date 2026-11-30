import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import MonthlyForecast from './MonthlyForecast'

afterEach(cleanup)

test('compares two synthetic dates and can display either month on its own', () => {
  render(<MonthlyForecast />)
  expect(screen.getByText(/synthetic snapshots/i)).toBeTruthy()
  expect(screen.getAllByRole('rowheader')).toHaveLength(20)
  const row = screen.getByRole('rowheader', { name: 'Amber FC' }).closest('tr')!
  const cells = () => within(row).getAllByRole('cell').map((cell) => cell.textContent)
  expect(cells()).toEqual(['21', '84.0', '75–93', '11', '82.0', '73–91'])

  fireEvent.change(screen.getByLabelText('Forecast date'), { target: { value: '1' } })
  expect(cells()).toEqual(['11', '82.0', '73–91', '21', '84.0', '75–93'])
  fireEvent.change(screen.getByLabelText('Compare with'), { target: { value: '' } })
  expect(cells()).toEqual(['11', '82.0', '73–91'])
  expect(screen.getByRole('columnheader', { name: '90% interval (2026-10-01)' })).toBeTruthy()
})
